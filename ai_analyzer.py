"""
Analisi musicale: tempo, griglia dei beat, battute, frasi, tonalità,
energia e presenza della voce.

La griglia è la base di tutte le transizioni: il BPM viene stimato
sull'intero brano (precisione di pochi centesimi) e vengono cercati il
primo beat di ogni battuta e l'inizio delle frasi da 8 battute.
"""

import os
from math import gcd

import numpy as np
import soundfile as sf
import librosa
from scipy.signal import butter, resample_poly, sosfilt

from beat_tracker import adjust_beats, track_beats
from harmony import note_profile


ANALYSIS_VERSION = 3
# Oltre questo scarto (secondi) una griglia fissa si sente fuori tempo.
MAX_DRIFT = 0.02

SAMPLE_RATE = 22050
HOP = 256
BARS_PER_PHRASE = 8

NOTE_NAMES = [
    "C", "C#", "D", "D#", "E", "F",
    "F#", "G", "G#", "A", "A#", "B"
]

MAJOR_PROFILE = np.array([
    6.35, 2.23, 3.48, 2.33, 4.38, 4.09,
    2.52, 5.19, 2.39, 3.66, 2.29, 2.88
])

MINOR_PROFILE = np.array([
    6.33, 2.68, 3.52, 5.38, 2.60, 3.53,
    2.54, 4.75, 3.98, 2.69, 3.34, 3.17
])


# ------------------------------------------------------
# LETTURA
# ------------------------------------------------------

def _load_mono(path):
    try:
        audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
    except Exception:
        # Formati non letti da soundfile (es. m4a).
        audio, _ = librosa.load(str(path), sr=SAMPLE_RATE, mono=True)
        return audio

    mono = audio.mean(axis=1)

    if rate != SAMPLE_RATE:
        divisor = gcd(int(rate), SAMPLE_RATE)
        mono = resample_poly(
            mono, SAMPLE_RATE // divisor, int(rate) // divisor
        ).astype(np.float32)

    return mono


# ------------------------------------------------------
# TONALITA'
# ------------------------------------------------------

def detect_key(y, sr=SAMPLE_RATE):
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=2048)
    profile = np.mean(chroma, axis=1)
    scores = []

    for mode, template in (
        ("major", MAJOR_PROFILE), ("minor", MINOR_PROFILE)
    ):
        for shift in range(12):
            value = np.corrcoef(profile, np.roll(template, shift))[0, 1]
            scores.append((
                float(value) if np.isfinite(value) else 0.0,
                f"{NOTE_NAMES[shift]} {mode}"
            ))

    scores.sort(reverse=True)
    confidence = float(np.clip((scores[0][0] - scores[1][0]) * 3, 0, 1))
    return scores[0][1], round(confidence, 3)


# ------------------------------------------------------
# TEMPO E GRIGLIA
# ------------------------------------------------------

def _tempo_spectrum(onset, frame_rate):
    size = 2 ** 20
    signal = (onset - onset.mean()) * np.hanning(len(onset))
    spectrum = np.abs(np.fft.rfft(signal, size))
    bpm_axis = np.fft.rfftfreq(size, 1.0 / frame_rate) * 60.0
    return bpm_axis, spectrum


def _peak_near(bpm_axis, spectrum, bpm, tolerance=0.03):
    low, high = np.searchsorted(
        bpm_axis, [bpm * (1 - tolerance), bpm * (1 + tolerance)]
    )

    if high <= low:
        return bpm, 0.0

    index = low + int(np.argmax(spectrum[low:high]))
    return float(bpm_axis[index]), float(spectrum[index])


def estimate_tempo(onset, frame_rate, initial):
    """
    Affina il tempo iniziale e corregge gli errori tipici
    (metà, doppio, terzine) confrontando le frequenze correlate.
    """
    bpm_axis, spectrum = _tempo_spectrum(onset, frame_rate)
    best = (initial, -1.0)

    for factor in (1, 2, 0.5, 1.5, 2 / 3, 4 / 3, 0.75):
        guess = initial * factor

        if not 65 <= guess <= 185:
            continue

        # Il doppio del tempo (ottavi) ha di solito il picco più nitido.
        eighth, eighth_power = _peak_near(bpm_axis, spectrum, guess * 2)
        beat, beat_power = _peak_near(bpm_axis, spectrum, guess)
        _, half_power = _peak_near(bpm_axis, spectrum, guess / 2)
        _, bar_power = _peak_near(bpm_axis, spectrum, guess / 4)
        _, sixteenth = _peak_near(bpm_axis, spectrum, guess * 4)

        prior = np.exp(-0.5 * (np.log2(guess / 112.0) / 0.55) ** 2)
        score = prior * (
            beat_power + 0.6 * eighth_power + 0.6 * half_power
            + 0.4 * bar_power + 0.4 * sixteenth
        )

        refined = beat if beat_power >= eighth_power else eighth / 2

        if score > best[1]:
            best = (refined, score)

    return best[0]


def fit_phase(onset, frame_rate, bpm):
    """Posizione del primo beat che meglio spiega gli attacchi."""
    period = 60.0 / bpm * frame_rate
    frames = np.arange(len(onset))
    offsets = np.arange(0, period, 0.25)
    count = int((len(onset) - period) / period)

    if count < 4:
        return 0.0, 0.0

    beats = np.arange(count) * period
    scores = np.array([
        np.interp(beats + offset, frames, onset).mean()
        for offset in offsets
    ])

    best = int(np.argmax(scores))
    contrast = float(scores[best] / (scores.mean() + 1e-9))
    return float(offsets[best] / frame_rate), contrast


def kick_ratio(drums, sr, bpm, first_beat):
    """
    Quanto la cassa è più forte a metà fra due beat che sui beat. Sopra 1
    la griglia segue il piatto in levare invece della cassa.
    """
    low = sosfilt(butter(4, 130, "lowpass", fs=sr, output="sos"), drums)
    level = librosa.feature.rms(
        y=low.astype(np.float32), hop_length=HOP, frame_length=1024
    )[0]
    attack = np.maximum(0, np.diff(level, prepend=level[:1]))
    beat = 60.0 / bpm
    beats = np.arange(first_beat, len(drums) / sr - beat, beat)
    on, half = (
        _per_slot(attack, sr / HOP, beats + shift).mean()
        for shift in (0.0, beat / 2)
    )
    return float(half / (on + 1e-9))


def grid_drift(onset, frame_rate, bpm, first_beat):
    """
    Scarto massimo (secondi) della griglia tra le varie parti del brano.
    Un valore alto indica un tempo non costante (batterista dal vivo).
    """
    beat = 60.0 / bpm
    length = int(16 * beat * frame_rate)
    deviations = []

    for start in range(0, len(onset) - length, length):
        part = onset[start:start + length]

        if part.mean() < onset.mean() * 0.5:
            continue

        phase, contrast = fit_phase(part, frame_rate, bpm)

        if contrast < 1.5:
            continue

        delta = (start / frame_rate + phase - first_beat) % beat
        # Un attacco sull'ottavo in levare non è una deriva.
        delta = min(delta, beat - delta, abs(delta - beat / 2))
        deviations.append(delta)

    return float(np.percentile(deviations, 80)) if deviations else 0.0


def _per_slot(values, frame_rate, times, before=0.03, after=0.07):
    """Massimo di un inviluppo attorno a ogni istante."""
    result = np.zeros(len(times))

    for i, moment in enumerate(times):
        a = max(0, int((moment - before) * frame_rate))
        b = max(a + 1, int((moment + after) * frame_rate))
        part = values[a:b]
        result[i] = part.max() if len(part) else 0.0

    return result


def _normalise(values):
    return (values - values.mean()) / (values.std() + 1e-9)


def find_downbeat(rhythm, chroma, sr, beats):
    """Quale dei 4 beat è il primo della battuta."""
    frame_rate = sr / HOP
    low = sosfilt(
        butter(4, 130, "lowpass", fs=sr, output="sos"), rhythm
    )
    mid = sosfilt(
        butter(4, [1200, 5000], "bandpass", fs=sr, output="sos"), rhythm
    )

    def attack(signal):
        level = librosa.feature.rms(
            y=signal.astype(np.float32), hop_length=HOP, frame_length=1024
        )[0]
        return np.maximum(0, np.diff(level, prepend=level[:1]))

    kick = _normalise(_per_slot(attack(low), frame_rate, beats))
    snare = _normalise(_per_slot(attack(mid), frame_rate, beats))

    chroma_rate = sr / 2048
    change = np.zeros(len(beats))

    for i in range(1, len(beats) - 1):
        a, b, c = (np.array(beats[i - 1:i + 2]) * chroma_rate).astype(int)
        before = chroma[:, a:max(a + 1, b)].mean(axis=1)
        after = chroma[:, b:max(b + 1, c)].mean(axis=1)
        change[i] = np.linalg.norm(after - before)

    change = _normalise(change)
    evidence = kick - 0.6 * snare + 1.2 * change
    scores = [evidence[phase::4].mean() for phase in range(4)]
    return int(np.argmax(scores))


# ------------------------------------------------------
# BATTUTE, FRASI, SEZIONI
# ------------------------------------------------------

def _bar_levels(signal, sr, bar_times, bar_length):
    levels = []

    for start in bar_times:
        a = max(0, int(start * sr))
        part = signal[a:int((start + bar_length) * sr)]
        levels.append(
            float(np.sqrt(np.mean(part ** 2))) if len(part) else 0.0
        )

    return np.array(levels)


def _bar_novelty(features, width=4):
    """Quanto cambia la musica all'inizio di ogni battuta."""
    novelty = np.zeros(len(features))

    for i in range(1, len(features)):
        before = features[max(0, i - width):i].mean(axis=0)
        after = features[i:i + width].mean(axis=0)
        novelty[i] = np.linalg.norm(after - before)

    return novelty


def find_phrase_phase(novelty):
    scores = [
        novelty[phase::BARS_PER_PHRASE].mean()
        for phase in range(min(BARS_PER_PHRASE, len(novelty)))
    ]
    return int(np.argmax(scores)) if scores else 0


def build_sections(bar_times, bar_length, energy, vocals, phrase, duration):
    sections = []
    starts = list(range(phrase, len(bar_times), BARS_PER_PHRASE))

    if phrase:
        starts.insert(0, 0)

    peak = max(float(np.max(energy)), 1e-6)

    for position, start in enumerate(starts):
        end = (
            starts[position + 1]
            if position + 1 < len(starts) else len(bar_times)
        )
        level = float(energy[start:end].mean() / peak)
        previous = sections[-1]["normalized_energy"] if sections else level

        if level < 0.45:
            kind = "low"
        elif level > 0.72:
            kind = "high"
        else:
            kind = "medium"

        if level > previous * 1.2:
            moment = "drop" if kind == "high" else "build"
        elif level < previous * 0.75:
            moment = "breakdown"
        else:
            moment = "energetic" if kind == "high" else "normal"

        sections.append({
            "start": round(float(bar_times[start]), 3),
            "end": round(
                min(duration, float(bar_times[end - 1]) + bar_length), 3
            ),
            "bar": int(start),
            "bars": int(end - start),
            "normalized_energy": round(level, 3),
            "vocals": round(float(vocals[start:end].mean()), 3),
            "type": kind,
            "moment": moment
        })

    return sections


# ------------------------------------------------------
# ANALISI COMPLETA
# ------------------------------------------------------

def analyze_track(file_path, stems=None):
    """
    Analizza un brano. Se sono disponibili gli stem usa la batteria per
    il ritmo e la traccia vocale per sapere dove si canta.
    """
    drums = vocals = None

    if stems:
        parts = {name: _load_mono(path) for name, path in stems.items()}
        length = min(len(part) for part in parts.values())
        parts = {name: part[:length] for name, part in parts.items()}
        y = sum(parts.values())
        drums, vocals = parts["drums"], parts["vocals"]
        harmonic = parts["bass"] + parts["other"]
    else:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"File non trovato: {file_path}")

        y = _load_mono(file_path)
        harmonic = y

    sr = SAMPLE_RATE
    duration = len(y) / sr

    if duration < 5:
        raise ValueError("Il brano è troppo corto per essere analizzato.")

    # La batteria isolata è affidabile solo se è davvero presente.
    use_drums = (
        drums is not None
        and np.sqrt(np.mean(drums ** 2)) > 0.15 * np.sqrt(np.mean(y ** 2))
    )
    rhythm = drums if use_drums else y

    frame_rate = sr / HOP
    onset = librosa.onset.onset_strength(y=rhythm, sr=sr, hop_length=HOP)

    if not np.any(onset > 0):
        raise ValueError("Nessun contenuto ritmico rilevato.")

    # Limita i colpi isolati molto forti.
    onset = np.minimum(onset, np.percentile(onset, 99.5))
    initial = float(np.atleast_1d(
        librosa.feature.tempo(onset_envelope=onset, sr=sr, hop_length=HOP)
    )[0])

    bpm = estimate_tempo(onset, frame_rate, initial)
    first_beat, contrast = fit_phase(onset, frame_rate, bpm)

    # Solo con la batteria isolata: il basso in levare trarrebbe in inganno.
    if use_drums and kick_ratio(drums, sr, bpm, first_beat) > 2.0:
        first_beat = (first_beat + 30.0 / bpm) % (60.0 / bpm)

    drift = grid_drift(onset, frame_rate, bpm, first_beat)

    beat_length = 60.0 / bpm
    bar_length = beat_length * 4
    beats = np.arange(first_beat, duration, beat_length)
    stable = bool(drift < 0.035 and contrast > 1.6)
    trust = None

    if not stable:
        # Suonato dal vivo: il tempo si segue beat per beat.
        found, level = track_beats(onset, frame_rate, bpm, duration)

        if np.mean(level) > 0.6:
            beats, trust, stable = found, level, True
            bpm = 60.0 * (len(beats) - 1) / (beats[-1] - beats[0])
            beat_length = 60.0 / bpm
            bar_length = beat_length * 4
    elif drift >= MAX_DRIFT:
        beats = adjust_beats(onset, frame_rate, bpm, first_beat, duration)
        trust = np.ones(len(beats))

    chroma = librosa.feature.chroma_stft(
        y=harmonic, sr=sr, hop_length=2048, n_fft=4096
    )
    downbeat = find_downbeat(rhythm, chroma, sr, beats)
    bar_times = beats[downbeat::4]

    energy = _bar_levels(y, sr, bar_times, bar_length)
    reference = float(np.percentile(energy, 90)) + 1e-6
    vocal_levels = (
        np.clip(
            _bar_levels(vocals, sr, bar_times, bar_length)
            / (0.35 * reference), 0, 1
        )
        if vocals is not None else np.zeros(len(bar_times))
    )
    low = sosfilt(butter(4, 150, "lowpass", fs=sr, output="sos"), y)
    high = sosfilt(butter(4, 4000, "highpass", fs=sr, output="sos"), y)

    features = np.column_stack([
        _normalise(energy),
        _normalise(_bar_levels(low, sr, bar_times, bar_length)),
        _normalise(_bar_levels(high, sr, bar_times, bar_length)),
        _normalise(vocal_levels)
    ])
    novelty = _bar_novelty(features)
    phrase = find_phrase_phase(novelty)

    sections = build_sections(
        bar_times, bar_length, energy, vocal_levels, phrase, duration
    )

    key, key_confidence = detect_key(harmonic, sr)
    active = energy[energy > 0.1 * reference]

    return {
        "version": ANALYSIS_VERSION,
        "file": str(file_path),
        "duration": round(duration, 2),
        "bpm": round(bpm, 3),
        "key": key,
        "key_confidence": key_confidence,
        "notes": note_profile(harmonic, sr),
        "first_beat": round(first_beat, 4),
        "grid": {
            "bpm": round(bpm, 4),
            "first_downbeat": round(float(bar_times[0]), 4),
            "phrase_bar": phrase,
            "drift": round(drift, 4),
            "contrast": round(contrast, 2),
            "stable": stable,
            "tracked": trust is not None,
            # Solo se il tempo varia: i beat, dal primo della battuta 0.
            **({} if trust is None else {
                "beats": [round(float(v), 4) for v in beats[downbeat:]]
            })
        },
        "bars": {
            **({} if trust is None else {
                "trust": [
                    round(float(trust[i:i + 4].min()), 2)
                    for i in range(downbeat, len(beats), 4)
                ]
            }),
            "energy": [round(float(v / reference), 3) for v in energy],
            "vocals": [round(float(v), 3) for v in vocal_levels]
        },
        "has_vocals": bool(vocals is not None and vocal_levels.max() > 0.3),
        "vocals_known": vocals is not None,
        "energy": {
            "average": round(float(active.mean()), 4),
            "maximum": round(float(energy.max()), 4),
            "minimum": round(float(energy.min()), 4)
        },
        "sections": sections,
        "transition_points": [
            {
                "time": section["start"],
                "bar": section["bar"],
                "score": round(1.0 - section["normalized_energy"], 3),
                "section": section["moment"]
            }
            for section in sections[1:]
        ]
    }
