import tempfile
import threading
from collections import deque
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.fft import irfft, rfft
from scipy.signal import butter, resample_poly, sosfilt

from beat_tracker import BeatMap
from performance import Source, build_layer, build_touch
from sistema import to_wav
from transitions import (
    INCOMING_AT, NEUTRAL, SHOWS, STYLES, TempoRide, automate
)
from uscite import AudioOutput


def voice_level(vocals, rate):
    """
    Quanto si canta ogni 50 ms, rispetto ai punti pieni della voce: serve a
    non lasciare il brano a metà di una parola.
    """
    size = rate // 20
    count = len(vocals) // size

    if not count:
        return None

    mono = vocals[:count * size].mean(axis=1).reshape(count, size)
    level = np.sqrt(np.mean(mono ** 2, axis=1))
    top = float(np.percentile(level, 90))
    # Uno stem quasi muto contiene solo resti degli altri strumenti.
    return level / top if top > 0.01 else np.zeros(count, np.float32)


def pitch_shift(audio, semitones):
    """
    Cambia l'intonazione mantenendo la durata (WSOLA + ricampionamento).
    Usato per portare una voce nella tonalità della base.
    """
    if abs(semitones) < 0.05:
        return audio

    factor = 2.0 ** (semitones / 12.0)
    frame, hop, search, size = 2048, 1024, 512, 4096
    window = np.hanning(frame + 1)[:frame].astype(np.float32)[:, None]

    padded = np.pad(audio, ((search, frame * 2 + search), (0, 0)))
    mono = padded.mean(axis=1)
    count = int(len(audio) * factor / hop)
    stretched = np.zeros((count * hop + frame, 2), dtype=np.float32)
    source = search

    for i in range(count):
        nominal = int(i * hop / factor) + search

        if i and nominal + search + frame < len(mono):
            # Cerca il segmento che prosegue meglio quello precedente.
            target = mono[source + hop:source + hop + frame]
            area = mono[nominal - search:nominal + search + frame]
            match = np.fft.irfft(
                np.fft.rfft(area, size)
                * np.conj(np.fft.rfft(target, size)),
                size
            )[:2 * search]
            power = np.cumsum(np.concatenate(([0.0], area ** 2)))
            norm = np.sqrt(
                power[frame:frame + 2 * search] - power[:2 * search] + 1e-6
            )
            source = nominal - search + int(np.argmax(match / norm))
        else:
            source = min(nominal, len(padded) - frame)

        start = i * hop
        stretched[start:start + frame] += (
            padded[source:source + frame] * window
        )

    # La lettura a velocità "factor" riporta la durata originale.
    points = np.minimum(
        np.arange(len(audio)) * factor, len(stretched) - 2
    )
    left = points.astype(np.int64)
    fraction = (points - left).astype(np.float32)[:, None]
    return (
        stretched[left] * (1.0 - fraction) + stretched[left + 1] * fraction
    ).astype(np.float32)


# Punti al secondo dell'onda che scorre sullo schermo.
DETAIL_RATE = 100


def wave_detail(mono, drums, rate):
    """Picchi del brano e della batteria (2 righe, valori 0..255)."""
    size = rate // DETAIL_RATE
    count = max(1, len(mono) // size)
    rows = []

    for part in (mono, drums):
        peaks = np.abs(
            np.resize(part, count * size).reshape(count, size)
        ).max(axis=1)
        top = float(np.percentile(peaks, 99.5)) or 1.0
        rows.append(np.clip(peaks / top * 255, 0, 255).astype(np.uint8))

    return np.stack(rows)


class Reverb:
    """
    Riverbero a convoluzione. La coda (rumore stereo che decade, più in
    fretta sugli acuti) è divisa in blocchi elaborati in frequenza: costa
    poco e accetta richieste di qualunque lunghezza.
    """

    SIZE = 1024
    SECONDS = 3.0
    _response = None

    @classmethod
    def _spectra(cls, rate):
        if cls._response is None:
            count = int(np.ceil(cls.SECONDS * rate / cls.SIZE))
            length = count * cls.SIZE
            time = np.arange(length)[:, None] / rate
            noise = np.random.default_rng(7).standard_normal((length, 2))
            high = sosfilt(
                butter(2, 3000, "highpass", fs=rate, output="sos"),
                noise, axis=0
            )
            # Decadimento di 60 dB: 2,8 secondi, 1,3 sugli acuti.
            tail = (noise - high) * 10.0 ** (-3.0 * time / 2.8)
            tail += high * 10.0 ** (-3.0 * time / 1.3)
            tail = sosfilt(
                butter(2, 180, "highpass", fs=rate, output="sos"),
                tail, axis=0
            )
            tail *= np.minimum(1.0, time / 0.015)
            tail *= np.minimum(1.0, (cls.SECONDS - time) / 0.3).clip(0, 1)
            tail /= np.sqrt(np.sum(tail ** 2, axis=0))
            parts = tail.astype(np.float32).reshape(count, cls.SIZE, 2)
            cls._response = rfft(parts, 2 * cls.SIZE, axis=1)

        return cls._response

    def __init__(self, rate):
        self.response = self._spectra(rate)
        self.spectra = np.zeros_like(self.response)
        self.input = np.zeros((2 * self.SIZE, 2), dtype=np.float32)
        self.output = np.zeros((self.SIZE, 2), dtype=np.float32)
        self.position = 0
        self.newest = 0
        # Blocchi ancora da suonare dopo l'ultimo ingresso.
        self.remaining = 0

    def process(self, samples, silent):
        result = np.empty_like(samples)
        done = 0

        if not silent:
            self.remaining = len(self.response) + 2

        while done < len(samples):
            size = min(len(samples) - done, self.SIZE - self.position)
            here = slice(self.position, self.position + size)
            result[done:done + size] = self.output[here]
            self.input[self.SIZE:][here] = samples[done:done + size]
            self.position += size
            done += size

            if self.position == self.SIZE:
                self._convolve()

        return result

    def _convolve(self):
        count = len(self.response)
        self.newest = (self.newest - 1) % count
        self.spectra[self.newest] = rfft(self.input, axis=0)
        split = count - self.newest
        total = np.einsum(
            "pfc,pfc->fc", self.spectra[self.newest:], self.response[:split]
        )

        if self.newest:
            total += np.einsum(
                "pfc,pfc->fc", self.spectra[:self.newest],
                self.response[split:]
            )

        self.output = irfft(total, 2 * self.SIZE, axis=0)[self.SIZE:]
        self.input[:self.SIZE] = self.input[self.SIZE:]
        self.position = 0
        self.remaining = max(0, self.remaining - 1)


def hermite(data, left, fraction):
    """Interpolazione a 4 punti: pulita anche cambiando velocità."""
    t = fraction.astype(np.float32)[:, None]
    y0, y1 = data[left - 1], data[left]
    y2, y3 = data[left + 1], data[left + 2]
    c1 = 0.5 * (y2 - y0)
    c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3
    c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2)
    return ((c3 * t + c2) * t + c1) * t + y1


class Stretcher:
    """
    Cambia la velocità senza cambiare l'intonazione, mentre si suona
    (WSOLA): il brano è ricomposto da frammenti di 46 ms sovrapposti,
    ognuno spostato di pochi millisecondi per combaciare col precedente.
    """

    HOP = 1024
    FRAME = 2 * HOP
    SEARCH = 300

    _window = (
        0.5 - 0.5 * np.cos(np.pi * (np.arange(HOP) + 0.5) / HOP)
    ).astype(np.float32)[:, None]
    # A parità di somiglianza vince lo spostamento minore: tiene il ritmo.
    _penalty = 1.2 * (np.arange(-SEARCH, SEARCH + 1) / SEARCH) ** 2

    def __init__(self, start, fetch):
        """Parte dal suono originale, senza stacchi."""
        data = fetch(int(start), self.FRAME)
        self.ready = np.zeros((0, 2), dtype=np.float32)
        self.tail = data[:self.HOP] * self._window[::-1]
        self.target = data.mean(axis=1)
        self.released = None
        # Cambio di intonazione: punto di lettura tra due campioni pronti,
        # e campione che li precede.
        self.phase = 0.0
        self.before = data[:1]

    def process(self, start, rate, frames, fetch, pitch=1.0):
        if pitch != 1.0 or self.phase:
            return self._shifted(start, rate, frames, fetch, pitch)

        parts, count = [self.ready], len(self.ready)

        while count < frames:
            parts.append(self._grain(start + rate * count, rate, fetch))
            count += self.HOP

        ready = np.concatenate(parts)
        self.ready = ready[frames:]
        return ready[:frames]

    def _shifted(self, start, rate, frames, fetch, pitch):
        """
        Intonazione diversa: il suono viene ricomposto più lungo (o più
        corto) e riletto più in fretta (o più piano) della stessa misura.
        """
        inner = rate / pitch
        end = self.phase + frames * pitch
        parts, count = [self.ready], len(self.ready)

        while count < end + 3:
            parts.append(self._grain(
                start + inner * (count - self.phase), inner, fetch
            ))
            count += self.HOP

        ready = np.concatenate([self.before] + parts)
        points = 1.0 + self.phase + np.arange(frames) * pitch
        left = points.astype(np.int64)
        result = hermite(ready, left, points - left)

        whole = int(end)
        self.before = ready[whole:whole + 1]
        self.ready = ready[whole + 1:]
        self.phase = end - whole
        return result

    def _grain(self, position, rate, fetch):
        # Il centro del frammento cade esattamente sulla posizione voluta.
        first = int(round(position + (rate - 1.0) * self.HOP))
        length, search = self.FRAME, self.SEARCH
        data = fetch(first - search, length + self.HOP + 2 * search)
        mono = data.mean(axis=1)

        area = mono[:length + 2 * search]
        size = 4096
        match = irfft(
            rfft(area, size) * np.conj(rfft(self.target, size)), size
        )[:2 * search + 1]
        power = np.concatenate(([0.0], np.cumsum(area.astype(float) ** 2)))
        energy = power[length:] - power[:2 * search + 1]
        scale = np.sqrt(energy * float(np.sum(self.target ** 2))) + 1e-6
        offset = int(np.argmax(match / scale - self._penalty))

        grain = data[offset:offset + length]
        result = self.tail + grain[:self.HOP] * self._window
        self.tail = grain[self.HOP:] * self._window[::-1]
        # Come proseguirebbe il suono: il prossimo frammento lo imita.
        self.target = mono[offset + self.HOP:offset + self.HOP + length]
        return result

    def release(self, samples):
        """Torna al suono originale; vero quando ha finito."""
        if self.released is None:
            count = len(self.ready)
            self.released = (
                np.concatenate((self.ready, self.tail)),
                np.concatenate((
                    np.zeros((count, 1), dtype=np.float32), self._window
                ))
            )

        rest, gain = self.released
        size = min(len(samples), len(rest))
        samples[:size] = samples[:size] * gain[:size] + rest[:size]
        self.released = (rest[size:], gain[size:])
        return len(rest) == size


class AudioEngine:
    STEM_NAMES = ("vocals", "drums", "bass", "other")

    TARGET_LOUDNESS = 0.2
    LOOP_FADE = 256
    SCRATCH_STEP = 256
    LOOP_BARS = (0.25, 0.5, 1, 2, 4, 8, 16)

    def __init__(
        self, sample_rate=44100, block_size=1024, start_stream=True,
        output=None
    ):
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.channels = 2
        self.lock = threading.RLock()

        self.decks = [None, None]
        self.stems = [None, None]
        self.grids = [None, None]
        self.trims = [1.0, 1.0]
        self.positions = [0.0, 0.0]
        self.playing = [False, False]

        self.volumes = [1.0, 1.0]
        self.master_volume = 0.85
        self.crossfader = 0.0
        self.playback_rates = [1.0, 1.0]
        # Vero: la velocità cambia senza toccare l'intonazione.
        self.key_lock = [False, False]
        # Variazione di velocità per secondo verso 1.0 dopo un beatmatch.
        self.rate_glide = [0.0, 0.0]
        # Intonazione (1.0 = originale) e suo ritorno, in semitoni/secondo.
        self.pitches = [1.0, 1.0]
        self.pitch_glide = [0.0, 0.0]
        # Anteprima: un altro motore suona al posto di questo, che intanto
        # resta fermo dov'è.
        self.monitor = None
        # Picchi più recenti per gli indicatori: deck A, deck B, uscita.
        self.levels = [0.0, 0.0, 0.0]
        self._heard = None
        # Un brano insegue i beat dell'altro (tempo che varia).
        self.link = None
        # Con l'audio acceso il campionatore lavora in sottofondo.
        self.background = start_stream
        # Traccia del campionatore per la transizione in corso (audio,
        # punto, velocità, volume) e tocco sul brano che suona da solo.
        self.show = None
        self.touch = None

        # LOOP
        self.loop_enabled = [False, False]
        self.loop_start = [0.0, 0.0]
        self.loop_end = [0.0, 0.0]
        self.loop_bars = [0, 0]

        # EFFETTI
        self.effects = [
            {"echo": False, "filter": False} for _ in range(2)
        ]
        self.effect_amounts = [
            {"echo": 0.35, "filter": 0.5} for _ in range(2)
        ]
        self.filter_modes = ["lowpass", "lowpass"]
        self.echo_bpm = [120.0, 120.0]
        self.eq = [
            {"bass": 1.0, "mid": 1.0, "high": 1.0} for _ in range(2)
        ]
        self.stem_controls = [
            self._default_stem_controls(),
            self._default_stem_controls()
        ]

        # TRANSIZIONI
        self.auto = [dict(NEUTRAL), dict(NEUTRAL)]
        self.armed = None
        self.transition = None
        self.events = deque(maxlen=32)

        # Stato interno dei processori audio.
        self._eq_filters = self._design_eq()
        Reverb._spectra(self.sample_rate)
        self._noise = np.random.default_rng(3).standard_normal(
            (self.sample_rate * 3, 2)
        ).astype(np.float32)
        self._dsp = [None, None]
        self._reset_deck_audio_state(0)
        self._reset_deck_audio_state(1)
        self._master_gain = self.master_volume
        self._limiter = 1.0
        # Punto da cui sfumare un deck appena fermato (evita i click).
        self._tail = [None, None]

        # Chi manda il suono al dispositivo ("output": quello scelto).
        self.output = AudioOutput(
            self._audio_callback, self._on_output, sample_rate, block_size,
            self.channels, output
        ) if start_stream else None

    # ==================================================
    # INIZIALIZZAZIONE
    # ==================================================

    @staticmethod
    def _default_stem_controls():
        return {
            name: {"volume": 1.0, "enabled": True, "solo": False}
            for name in AudioEngine.STEM_NAMES
        }

    @property
    def stream(self):
        return self.output.stream if self.output else None

    @property
    def stream_error(self):
        return self.output.error if self.output else None

    def _on_output(self, state, name):
        self.events.append(("output", {"state": state, "name": name}))

    @staticmethod
    def _ensure_stereo(audio):
        audio = np.asarray(audio, dtype=np.float32)

        if audio.ndim == 1:
            audio = np.column_stack((audio, audio))
        elif audio.shape[1] == 1:
            audio = np.repeat(audio, 2, axis=1)
        elif audio.shape[1] > 2:
            audio = audio[:, :2]

        return np.ascontiguousarray(audio, dtype=np.float32)

    @staticmethod
    def _read_file(file_path):
        try:
            return sf.read(str(file_path), dtype="float32", always_2d=True)
        except sf.LibsndfileError:
            # Formato che soundfile non legge (m4a).
            with tempfile.TemporaryDirectory() as folder:
                wav = Path(folder) / "brano.wav"

                if not to_wav(file_path, wav):
                    raise
                return sf.read(str(wav), dtype="float32", always_2d=True)

    def _load_audio_file(self, file_path):
        audio, source_rate = self._read_file(file_path)
        audio = self._ensure_stereo(audio)

        if len(audio) == 0:
            raise ValueError(f"Il file audio è vuoto: {file_path}")

        if source_rate != self.sample_rate:
            divisor = gcd(int(source_rate), int(self.sample_rate))
            audio = resample_poly(
                audio,
                self.sample_rate // divisor,
                int(source_rate) // divisor,
                axis=0
            ).astype(np.float32)

        return np.ascontiguousarray(audio)

    @staticmethod
    def _validate_deck(deck):
        if deck not in (0, 1):
            raise ValueError("Deck non valido.")

    def _validate_stem(self, deck, stem):
        self._validate_deck(deck)

        if stem not in self.STEM_NAMES:
            raise ValueError(f"Stem non valido: {stem}")

    # ==================================================
    # CARICAMENTO
    # ==================================================

    def prepare(self, file_path=None, stems=None, vocal_shift=0.0):
        """
        Legge un brano dal disco senza toccare i deck: può essere eseguito
        in un thread separato mentre la musica suona.
        """
        loaded = None

        if stems:
            missing = [n for n in self.STEM_NAMES if not stems.get(n)]

            if missing:
                raise ValueError("Stem mancanti: " + ", ".join(missing))

            loaded = {
                name: self._load_audio_file(stems[name])
                for name in self.STEM_NAMES
            }
            length = min(len(part) for part in loaded.values())
            loaded = {
                name: part[:length] for name, part in loaded.items()
            }

            if vocal_shift:
                loaded["vocals"] = pitch_shift(
                    loaded["vocals"], vocal_shift
                )

            mono = sum(part.mean(axis=1) for part in loaded.values())
            audio = None
        else:
            audio = self._load_audio_file(file_path)
            mono = audio.mean(axis=1)

        # Volume percepito: livello delle parti piene del brano.
        size = self.sample_rate // 10
        count = max(1, len(mono) // size)
        blocks = np.resize(mono, count * size).reshape(count, size)
        levels = np.sqrt(np.mean(blocks ** 2, axis=1))
        loudness = float(np.percentile(levels, 80))
        trim = float(np.clip(
            self.TARGET_LOUDNESS / max(loudness, 1e-4), 0.4, 2.0
        ))

        envelope = np.array([
            part.max() if len(part) else 0.0
            for part in np.array_split(np.abs(mono), 900)
        ])
        envelope = envelope / (envelope.max() or 1.0)

        return {
            "audio": audio,
            "stems": loaded,
            "trim": trim,
            "envelope": envelope.tolist(),
            "voice": voice_level(
                loaded["vocals"], self.sample_rate
            ) if loaded else None,
            "detail": wave_detail(
                mono, loaded["drums"].mean(axis=1) if loaded else mono,
                self.sample_rate
            ),
            "duration": len(mono) / self.sample_rate
        }

    def attach(self, deck, prepared, grid=None):
        """Mette su un deck un brano preparato (operazione immediata)."""
        self._validate_deck(deck)

        with self.lock:
            self._cancel_transition_if_deck(deck)
            self.link = None

            self.decks[deck] = prepared["audio"]
            self.stems[deck] = prepared["stems"]
            self.trims[deck] = prepared["trim"]
            self.grids[deck] = dict(grid) if grid else None
            self.positions[deck] = 0.0
            self.playing[deck] = False
            self._reset_rate(deck)
            self._reset_loop(deck)
            self.effects[deck] = {"echo": False, "filter": False}
            self.eq[deck] = {"bass": 1.0, "mid": 1.0, "high": 1.0}
            self.auto[deck] = dict(NEUTRAL)
            self.reset_stem_controls(deck)
            self._reset_deck_audio_state(deck)
            self._tail[deck] = None

            if grid:
                self.set_echo_bpm(deck, grid["bpm"])

        return True

    def set_grid(self, deck, grid):
        """Griglia di un brano analizzato quando è già sul deck."""
        self._validate_deck(deck)

        with self.lock:
            self.grids[deck] = dict(grid)

            # Durante un mix l'echo segue il tempo comune ai due brani.
            if not self.transition:
                self.set_echo_bpm(
                    deck, grid["bpm"] * self.playback_rates[deck]
                )

    def use_stems(self, deck, prepared):
        """
        Sostituisce il brano caricato con i suoi stem senza fermarlo:
        posizione, volume, effetti e mix prenotato restano gli stessi.
        """
        self._validate_deck(deck)

        with self.lock:
            if not self.is_loaded(deck) or not prepared["stems"]:
                return False

            self.stems[deck] = prepared["stems"]
            self.decks[deck] = None
            self._dsp[deck]["stems"] = {
                name: None for name in self.STEM_NAMES
            }
            self.positions[deck] = min(
                self.positions[deck], self.get_duration(deck)
            )
            return True

    def load(self, deck, file_path, grid=None):
        return self.attach(deck, self.prepare(file_path), grid)

    def load_stems(self, deck, stems_dict, grid=None):
        return self.attach(deck, self.prepare(stems=stems_dict), grid)

    def is_loaded(self, deck):
        return self.decks[deck] is not None or self.stems[deck] is not None

    def _length(self, deck):
        if self.stems[deck]:
            return len(self.stems[deck]["vocals"])
        if self.decks[deck] is not None:
            return len(self.decks[deck])
        return 0

    def _reset_rate(self, deck):
        self.playback_rates[deck] = 1.0
        self.rate_glide[deck] = 0.0
        self.key_lock[deck] = False
        self.pitches[deck] = 1.0
        self.pitch_glide[deck] = 0.0

    def _return_home(self, deck, frames):
        """Ritorno graduale a velocità e intonazione originali."""
        seconds = frames / self.sample_rate

        if self.rate_glide[deck]:
            step = self.rate_glide[deck] * seconds
            distance = 1.0 - self.playback_rates[deck]

            if abs(distance) <= step:
                self.playback_rates[deck] = 1.0
                self.rate_glide[deck] = 0.0
            else:
                self.playback_rates[deck] += float(np.sign(distance) * step)

        if self.pitch_glide[deck]:
            step = self.pitch_glide[deck] * seconds
            distance = -12.0 * float(np.log2(self.pitches[deck]))

            if abs(distance) <= step:
                self.pitches[deck] = 1.0
                self.pitch_glide[deck] = 0.0
            else:
                self.pitches[deck] *= 2.0 ** (
                    float(np.sign(distance)) * step / 12.0
                )

        if self.playback_rates[deck] == self.pitches[deck] == 1.0:
            self._reset_rate(deck)

    def _start_glides(self, deck, tempo):
        """Il brano torna com'era in 16 battute."""
        seconds = 16 * 240.0 / tempo
        self.rate_glide[deck] = (
            abs(1.0 - self.playback_rates[deck]) / seconds
        )
        self.pitch_glide[deck] = (
            abs(12.0 * float(np.log2(self.pitches[deck]))) / seconds
        )

    def settled_rate(self, deck):
        """Velocità del brano una volta finito il ritorno graduale."""
        return 1.0 if self.rate_glide[deck] else self.playback_rates[deck]

    # ==================================================
    # LOOP
    # ==================================================

    def _reset_loop(self, deck):
        self.loop_enabled[deck] = False
        self.loop_start[deck] = 0.0
        self.loop_end[deck] = 0.0
        self.loop_bars[deck] = 0

    def _beat_map(self, deck):
        grid = self.grids[deck]
        return BeatMap(
            grid["bpm"], grid["first_downbeat"], grid.get("beats")
        )

    def _follow(self, frames):
        """Velocità con cui il secondo brano resta sui beat del primo."""
        link = self.link
        leader, follower = link["leader"], link["follower"]

        if not self.playing[follower] and self.transition:
            # Deve ancora entrare.
            return

        if not all(self.playing) or self.auto[follower]["speed"] != 1.0:
            self.link = None
            return

        if any(self.loop_enabled):
            # Durante un loop la velocità resta quella: si riaggancia dopo.
            link["looped"] = link["waiting"] = True
            return

        if link.get("waiting"):
            # Il loop ha spostato i brani di qualche beat intero.
            link["waiting"] = False
            passed = (
                link["follow_map"].beat(self.positions[follower])
                - link["follow_beat"]
            ) / link["ratio"]
            now = link["lead_map"].beat(self.positions[leader])
            link["lead_beat"] += round(now - passed - link["lead_beat"])

        seconds = frames / self.sample_rate
        ahead = self.positions[leader] + (
            seconds * self.playback_rates[leader]
        )
        beats = link["lead_map"].beat(ahead) - link["lead_beat"]
        target = link["follow_map"].time(
            link["follow_beat"] + beats * link["ratio"]
        )
        distance = target - self.positions[follower]

        if abs(distance - seconds) > 0.1:
            # Uno dei due è stato spostato a mano.
            self.link = None
            return

        self.playback_rates[follower] = float(
            np.clip(distance / seconds, 0.8, 1.25)
        )

    def _beat_before(self, deck, seconds):
        """Ultimo beat della griglia prima dell'istante indicato."""
        grid = self.grids[deck]

        if not grid:
            return seconds

        if grid.get("beats"):
            beats = self._beat_map(deck)
            return beats.time(np.floor(beats.beat(seconds) + 0.05))

        beat = 60.0 / grid["bpm"]
        count = np.floor(
            (seconds - grid["first_downbeat"]) / beat + 0.05
        )
        return float(grid["first_downbeat"] + count * beat)

    def set_loop(self, deck, bars, bpm=None):
        """
        Loop agganciato alla griglia: parte dal beat appena suonato e la
        riproduzione prosegue senza salti.
        """
        self._validate_deck(deck)

        if bars not in self.LOOP_BARS:
            raise ValueError(
                "Il loop deve essere di 1/4, 1/2, 1, 2, 4, 8 o 16 battute."
            )

        with self.lock:
            duration = self.get_duration(deck)

            if duration <= 0:
                return False

            grid = self.grids[deck]
            tempo = grid["bpm"] if grid else float(bpm or 120.0)
            length = bars * 240.0 / tempo
            start = self._beat_before(deck, self.positions[deck])

            if grid and grid.get("beats"):
                beats = self._beat_map(deck)
                length = beats.time(beats.beat(start) + 4 * bars) - start

            if start + length > duration:
                start = self._beat_before(deck, duration - length)

            start = max(0.0, start)

            if start + length > duration + 0.01:
                return False

            self.loop_start[deck] = start
            self.loop_end[deck] = start + length
            self.loop_bars[deck] = bars
            self.loop_enabled[deck] = True
            return True

    def disable_loop(self, deck):
        if deck in (0, 1):
            with self.lock:
                self._reset_loop(deck)

    def get_loop_status(self, deck):
        with self.lock:
            return {
                "enabled": self.loop_enabled[deck],
                "bars": self.loop_bars[deck],
                "start": self.loop_start[deck],
                "end": self.loop_end[deck]
            }

    # ==================================================
    # STEM
    # ==================================================

    def set_stem_mix(self, deck, stem, enabled=None, volume=None):
        self._validate_stem(deck, stem)

        with self.lock:
            settings = self.stem_controls[deck][stem]

            if enabled is not None:
                settings["enabled"] = bool(enabled)

            if volume is not None:
                settings["volume"] = float(np.clip(volume, 0.0, 1.5))

    def set_stem_volume(self, deck, stem, volume):
        self.set_stem_mix(deck, stem, volume=volume)

    def set_stem_mute(self, deck, stem, muted):
        self.set_stem_mix(deck, stem, enabled=not muted)

    def set_stem_solo(self, deck, stem, solo):
        self._validate_stem(deck, stem)

        with self.lock:
            self.stem_controls[deck][stem]["solo"] = bool(solo)

    def reset_stem_controls(self, deck):
        if deck in (0, 1):
            with self.lock:
                self.stem_controls[deck] = self._default_stem_controls()

    def get_stem_status(self, deck):
        with self.lock:
            return {
                name: dict(values)
                for name, values in self.stem_controls[deck].items()
            }

    def _stem_target(self, deck, name):
        controls = self.stem_controls[deck]
        settings = controls[name]
        solo = any(item["solo"] for item in controls.values())
        audible = settings["solo"] if solo else settings["enabled"]
        base = settings["volume"] if audible else 0.0
        return base * self.auto[deck][name]

    # ==================================================
    # RIPRODUZIONE
    # ==================================================

    def play(self, deck):
        if deck not in (0, 1):
            return

        with self.lock:
            if not self.is_loaded(deck) or self.playing[deck]:
                return

            if self.positions[deck] >= self.get_duration(deck) - 0.01:
                self.positions[deck] = (
                    self.loop_start[deck] if self.loop_enabled[deck] else 0.0
                )

            self._start_deck(deck)

    def _start_deck(self, deck):
        self._reset_deck_audio_state(deck)
        self._tail[deck] = None
        self.playing[deck] = True

    def _halt_deck(self, deck):
        if self.playing[deck]:
            self._tail[deck] = self.positions[deck]
        self.playing[deck] = False

    def pause(self, deck):
        if deck in (0, 1):
            with self.lock:
                self._halt_deck(deck)

    def stop(self, deck):
        if deck not in (0, 1):
            return

        with self.lock:
            self._cancel_transition_if_deck(deck)
            self._halt_deck(deck)
            self.positions[deck] = 0.0
            self._reset_rate(deck)
            self._reset_loop(deck)

    def stop_all(self):
        with self.lock:
            self.show = self.touch = None
            self.disarm()
            self.cancel_transition()
            self.stop(0)
            self.stop(1)

    def seek(self, deck, seconds):
        if deck not in (0, 1):
            return

        with self.lock:
            position = float(
                np.clip(seconds, 0.0, self.get_duration(deck))
            )

            if self.loop_enabled[deck] and not (
                self.loop_start[deck] <= position < self.loop_end[deck]
            ):
                self._reset_loop(deck)

            self.positions[deck] = position

    def get_position(self, deck):
        return self.positions[deck] if deck in (0, 1) else 0.0

    def get_duration(self, deck):
        if deck not in (0, 1):
            return 0.0
        return self._length(deck) / self.sample_rate

    # ==================================================
    # LETTURA AUDIO
    # ==================================================

    @staticmethod
    def _curve(start, end, frames):
        """Rampa di guadagno che termina esattamente sul valore finale."""
        if start == end:
            return end
        return np.linspace(
            start, end, frames + 1, dtype=np.float32
        )[1:, None]

    def _fetch(self, deck, base, count, loop):
        """Mixa gli stem (o legge il brano) nell'intervallo richiesto."""
        total = self._length(deck)
        stems = self.stems[deck]
        extra = fade = outside = None

        if loop is None and base >= 0 and base + count <= total:
            index = slice(base, base + count)
        else:
            index = np.arange(base, base + count)

            if loop:
                start, length = loop
                end = start + length
                index = np.where(
                    index >= end, start + (index - start) % length, index
                )
                # Dissolvenza sul punto di giunzione, per evitare il click.
                zone = index - (end - self.LOOP_FADE)

                if start >= self.LOOP_FADE and np.any(zone >= 0):
                    fade = np.clip(
                        zone / self.LOOP_FADE, 0.0, 1.0
                    ).astype(np.float32)[:, None]
                    extra = np.where(zone >= 0, index - length, index)
                    extra = np.clip(extra, 0, total - 1)

            outside = (index < 0) | (index >= total)
            index = np.clip(index, 0, total - 1)

        def read(source):
            data = source[index]
            if extra is not None:
                data = data * (1.0 - fade) + source[extra] * fade
            return data

        if stems:
            result = np.zeros((count, 2), dtype=np.float32)
            gains = self._dsp[deck]["stems"]

            for name in self.STEM_NAMES:
                target = self._stem_target(deck, name)
                current = target if gains[name] is None else gains[name]
                gains[name] = target

                if current == 0.0 and target == 0.0:
                    continue

                result += read(stems[name]) * self._curve(
                    current, target, count
                )
        else:
            result = np.array(read(self.decks[deck]), dtype=np.float32)

        if outside is not None and outside.any():
            result[outside] = 0.0

        return result

    def _read_source(self, deck, frames):
        base_rate = self.playback_rates[deck]
        speed = self.auto[deck]["speed"]
        previous = self._dsp[deck]["speed"]
        self._dsp[deck]["speed"] = speed
        rate = base_rate * speed
        start = self.positions[deck] * self.sample_rate
        loop = None

        if self.loop_enabled[deck]:
            loop_start = int(round(self.loop_start[deck] * self.sample_rate))
            loop_end = int(round(self.loop_end[deck] * self.sample_rate))

            if loop_end - loop_start > 2 * self.LOOP_FADE:
                loop = (loop_start, loop_end - loop_start)

        first = int(np.floor(start + 1e-3))
        stretcher = self._dsp[deck]["stretcher"]
        locked = (
            self.key_lock[deck]
            and (base_rate != 1.0 or self.pitches[deck] != 1.0)
            and speed == 1.0 and previous == 1.0
        )

        if locked:
            def fetch(base, count):
                # I volumi degli stem valgono per tutto il frammento: a
                # sfumarli pensa la sovrapposizione.
                self._dsp[deck]["stems"] = {
                    name: self._stem_target(deck, name)
                    for name in self.STEM_NAMES
                }
                return self._fetch(deck, base, count, loop)

            if stretcher is None or stretcher.released is not None:
                stretcher = Stretcher(start, fetch)
                self._dsp[deck]["stretcher"] = stretcher

            samples = stretcher.process(
                start, rate, frames, fetch, self.pitches[deck]
            )
            following = start + frames * rate
        elif rate == 1.0 and speed == previous and abs(start - first) < 1e-3:
            samples = self._fetch(deck, first, frames, loop)
            following = float(first + frames)
        else:
            if speed == previous:
                path = start + np.arange(frames) * rate
                following = start + frames * rate
            else:
                # Il disco rallenta o torna indietro senza scalini.
                steps = base_rate * np.linspace(
                    previous, speed, frames + 1
                )[1:]
                path = start + np.concatenate(([0.0], np.cumsum(steps[:-1])))
                following = float(start + steps.sum())

            first = int(np.floor(path.min()))
            count = int(np.floor(path.max())) - first + 4
            data = self._fetch(deck, first - 1, count, loop)
            points = path - first + 1
            left = np.minimum(points.astype(np.int64), count - 3)
            samples = hermite(data, left, points - left)
            following = max(0.0, following)

        if stretcher and not locked and stretcher.release(samples):
            self._dsp[deck]["stretcher"] = None

        if loop and following >= loop[0] + loop[1]:
            following = loop[0] + (following - loop[0]) % loop[1]

        if self.touch and self.touch["deck"] == deck:
            samples = self._apply_touch(deck, samples, start)

        self.positions[deck] = following / self.sample_rate

        if not loop and following >= self._length(deck):
            self.positions[deck] = self.get_duration(deck)
            self.playing[deck] = False

        if self.rate_glide[deck] or self.pitch_glide[deck]:
            self._return_home(deck, frames)

        return samples

    def _process_deck(self, deck, frames, gain):
        """Catena completa: lettura, EQ, filtro, volume, echo."""
        state = self._dsp[deck]

        if self.playing[deck]:
            samples = self._read_source(deck, frames)
        elif self._tail[deck] is not None:
            # Ultimo blocco sfumato di un deck appena fermato.
            position = self.positions[deck]
            self.positions[deck] = self._tail[deck]
            samples = self._read_source(deck, frames)
            self.positions[deck] = position
            self._tail[deck] = None
            gain = 0.0
        elif state["echo_level"] > 1e-4 or (
            state["reverb"] and state["reverb"].remaining
        ):
            # Code di echo e riverbero di un deck già fermo.
            return self._apply_reverb(deck, self._apply_echo(
                deck, np.zeros((frames, 2), dtype=np.float32)
            ))
        else:
            return None

        samples = samples * self.trims[deck]
        samples = self._apply_eq(deck, samples)
        samples = self._apply_filter(deck, samples)
        samples = self._apply_gate(deck, samples)

        if state["gain"] is None:
            # Avvio: attacco quasi istantaneo, senza click.
            state["gain"] = gain
            size = min(64, frames)
            samples[:size] *= np.linspace(
                0, 1, size, dtype=np.float32
            )[:, None]

        samples = samples * self._curve(state["gain"], gain, frames)
        state["gain"] = gain
        samples = self._apply_reverb(deck, self._apply_echo(deck, samples))
        return self._apply_noise(deck, samples)

    def _reset_deck_audio_state(self, deck):
        self._dsp[deck] = {
            "gain": None,
            "bands": None,
            "stems": {name: None for name in self.STEM_NAMES},
            "eq": [np.zeros((2, 2, 2)) for _ in range(4)],
            "filter": np.zeros((1, 2, 2)),
            "filter_mode": None,
            "filter_amount": 0.0,
            "echo_buffer": np.zeros(
                (self.sample_rate * 2, 2), dtype=np.float32
            ),
            "echo_position": 0,
            "echo_send": 0.0,
            "speed": 1.0,
            "stretcher": None,
            "gate": 1.0,
            "reverb": None,
            "reverb_send": 0.0,
            "noise": 0.0,
            "noise_state": np.zeros((1, 2, 2)),
            "noise_position": 0,
            "echo_level": 0.0
        }

    # ==================================================
    # EQUALIZZATORE
    # ==================================================

    def _design_eq(self):
        # Crossover Linkwitz-Riley: i bassi si tolgono davvero (24 dB/ott)
        # e con i controlli a 1.0 il timbro resta invariato.
        def linkwitz(frequency, kind):
            section = butter(
                2, frequency, kind, fs=self.sample_rate, output="sos"
            )
            return np.vstack((section, section))

        return [
            linkwitz(200, "lowpass"), linkwitz(200, "highpass"),
            linkwitz(2500, "lowpass"), linkwitz(2500, "highpass")
        ]

    def set_eq(self, deck, band, value):
        if deck in (0, 1) and band in ("bass", "mid", "high"):
            with self.lock:
                self.eq[deck][band] = float(np.clip(value, 0.0, 2.0))

    def reset_eq(self, deck):
        if deck in (0, 1):
            with self.lock:
                self.eq[deck] = {"bass": 1.0, "mid": 1.0, "high": 1.0}

    def _apply_eq(self, deck, samples):
        dsp = self._dsp[deck]
        state = dsp["eq"]
        frames = len(samples)

        def run(i, data):
            result, state[i] = sosfilt(
                self._eq_filters[i], data, axis=0, zi=state[i]
            )
            return result

        low = run(0, samples)
        rest = run(1, samples)
        mid = run(2, rest)
        high = run(3, rest)

        target = [
            self.eq[deck][band] * self.auto[deck]["eq_" + band]
            for band in ("bass", "mid", "high")
        ]
        current = dsp["bands"] or target
        dsp["bands"] = target

        return (
            low * self._curve(current[0], target[0], frames)
            + mid * self._curve(current[1], target[1], frames)
            + high * self._curve(current[2], target[2], frames)
        ).astype(np.float32)

    # ==================================================
    # FILTRO ED ECHO
    # ==================================================

    def set_effect(self, deck, effect, enabled):
        if deck in (0, 1) and effect in ("echo", "filter"):
            with self.lock:
                self.effects[deck][effect] = bool(enabled)

    def set_effect_amount(self, deck, effect, amount):
        if deck in (0, 1) and effect in ("echo", "filter"):
            with self.lock:
                self.effect_amounts[deck][effect] = float(
                    np.clip(amount, 0.0, 1.0)
                )

    def set_filter_mode(self, deck, mode):
        if mode not in ("lowpass", "highpass"):
            raise ValueError("Modalità filtro non valida.")

        if deck in (0, 1):
            with self.lock:
                self.filter_modes[deck] = mode

    def _apply_filter(self, deck, samples):
        dsp = self._dsp[deck]
        leaving = False

        if self.auto[deck]["filter"]:
            mode, amount = self.auto[deck]["filter"]
        elif self.effects[deck]["filter"]:
            mode = self.filter_modes[deck]
            amount = self.effect_amounts[deck]["filter"]
        elif dsp["filter_mode"]:
            # Filtro appena tolto: un ultimo blocco sfumato, senza click.
            mode, amount = dsp["filter_mode"], dsp["filter_amount"]
            leaving = True
        else:
            return samples

        dsp["filter_amount"] = amount

        # Corsa logaritmica, come la manopola di un mixer.
        if mode == "lowpass":
            cutoff = 18000.0 * (250.0 / 18000.0) ** amount
        else:
            cutoff = 20.0 * (4000.0 / 20.0) ** amount

        w = 2.0 * np.pi * cutoff / self.sample_rate
        cos_w = np.cos(w)
        alpha = np.sin(w) / (2.0 * 0.9)
        a0 = 1.0 + alpha

        if mode == "lowpass":
            b1 = (1.0 - cos_w) / a0
            b0 = b1 / 2.0
        else:
            b1 = -(1.0 + cos_w) / a0
            b0 = -b1 / 2.0

        section = np.array([[
            b0, b1, b0, 1.0, -2.0 * cos_w / a0, (1.0 - alpha) / a0
        ]])
        fresh = dsp["filter_mode"] != mode

        if fresh:
            dsp["filter"] = np.zeros((1, 2, 2))
            dsp["filter_mode"] = mode

        result, dsp["filter"] = sosfilt(
            section, samples, axis=0, zi=dsp["filter"]
        )

        if fresh:
            blend = self._curve(0.0, 1.0, len(samples))
            result = samples * (1.0 - blend) + result * blend
        elif leaving:
            blend = self._curve(1.0, 0.0, len(samples))
            result = samples * (1.0 - blend) + result * blend
            dsp["filter_mode"] = None

        return result.astype(np.float32)

    def set_echo_bpm(self, deck, bpm):
        if deck in (0, 1):
            with self.lock:
                self.echo_bpm[deck] = float(np.clip(bpm, 60.0, 200.0))

    def _apply_echo(self, deck, samples):
        """
        Echo a tempo (3/4 di beat) dopo il volume: abbassando il canale
        la coda continua a suonare.
        """
        dsp = self._dsp[deck]
        send = self.auto[deck]["echo"]

        if self.effects[deck]["echo"]:
            send = max(send, self.effect_amounts[deck]["echo"])

        previous = dsp["echo_send"]
        dsp["echo_send"] = send

        if send == 0.0 and previous == 0.0 and dsp["echo_level"] <= 1e-4:
            return samples

        frames = len(samples)
        buffer = dsp["echo_buffer"]
        size = len(buffer)
        delay = int(45.0 / self.echo_bpm[deck] * self.sample_rate)
        write = (dsp["echo_position"] + np.arange(frames)) % size
        delayed = buffer[(write - delay) % size]

        buffer[write] = (
            samples * self._curve(previous, send, frames) + delayed * 0.55
        )
        dsp["echo_position"] = int((write[-1] + 1) % size)

        # Livello residuo: decade con il feedback quando non entra nulla.
        dsp["echo_level"] = max(
            float(np.abs(buffer[write]).max()),
            dsp["echo_level"] * 0.55 ** (frames / delay)
        )
        return samples + delayed

    # ==================================================
    # RIVERBERO, GATE E RUMORE (solo nelle transizioni)
    # ==================================================

    def _apply_reverb(self, deck, samples):
        dsp = self._dsp[deck]
        send = self.auto[deck]["reverb"]
        previous = dsp["reverb_send"]
        silent = send == 0.0 and previous == 0.0

        if silent and not (dsp["reverb"] and dsp["reverb"].remaining):
            return samples

        if dsp["reverb"] is None:
            dsp["reverb"] = Reverb(self.sample_rate)

        dsp["reverb_send"] = send
        return samples + dsp["reverb"].process(
            samples * self._curve(previous, send, len(samples)), silent
        )

    def _apply_gate(self, deck, samples):
        """Taglia il suono a tempo con la transizione."""
        dsp = self._dsp[deck]
        gate = self.auto[deck]["gate"]

        if not gate or not self.transition:
            if dsp["gate"] != 1.0:
                samples = samples * self._curve(
                    dsp["gate"], 1.0, len(samples)
                )
                dsp["gate"] = 1.0
            return samples

        division, depth = gate
        frames = len(samples)
        state = self.transition
        # "elapsed" indica già la fine di questo tratto.
        begin = state["elapsed"] - frames / self.sample_rate
        cycle = 60.0 / (state["tempo"] * division)
        phase = ((begin + np.arange(frames) / self.sample_rate) / cycle) % 1.0
        # Aperto nella prima metà, con bordi di 4 ms contro i click.
        edge = 0.004 / cycle
        opened = np.clip(phase / edge, 0.0, 1.0) * np.clip(
            (0.55 - phase) / edge, 0.0, 1.0
        )
        shape = (1.0 - depth * (1.0 - opened)).astype(np.float32)
        dsp["gate"] = float(shape[-1])
        return samples * shape[:, None]

    def _apply_noise(self, deck, samples):
        """Fruscio filtrato che sale: crea tensione prima del cambio."""
        dsp = self._dsp[deck]
        level = self.auto[deck]["noise"]
        previous = dsp["noise"]
        dsp["noise"] = level

        if level == 0.0 and previous == 0.0:
            return samples

        frames = len(samples)
        source = self._noise
        index = (dsp["noise_position"] + np.arange(frames)) % len(source)
        dsp["noise_position"] = int((index[-1] + 1) % len(source))

        # Passa-banda che si sposta da 400 Hz a 9 kHz.
        cutoff = 400.0 * (9000.0 / 400.0) ** self.auto[deck]["sweep"]
        w = 2.0 * np.pi * cutoff / self.sample_rate
        alpha = np.sin(w) / 1.6
        a0 = 1.0 + alpha
        section = np.array([[
            alpha / a0, 0.0, -alpha / a0,
            1.0, -2.0 * np.cos(w) / a0, (1.0 - alpha) / a0
        ]])
        noise, dsp["noise_state"] = sosfilt(
            section, source[index], axis=0, zi=dsp["noise_state"]
        )
        return samples + noise.astype(np.float32) * self._curve(
            previous, level, frames
        )

    # ==================================================
    # VELOCITA'
    # ==================================================

    def set_rate(self, deck, rate):
        """Velocità di riproduzione (1.0 = originale), massimo ±15%."""
        with self.lock:
            self.link = None
            self.rate_glide[deck] = 0.0
            self.playback_rates[deck] = float(np.clip(rate, 0.85, 1.15))

    # ==================================================
    # MIXER
    # ==================================================

    def set_volume(self, deck, volume):
        if deck in (0, 1):
            with self.lock:
                self.volumes[deck] = float(np.clip(volume, 0.0, 1.0))

    def set_master_volume(self, volume):
        with self.lock:
            self.master_volume = float(np.clip(volume, 0.0, 1.0))

    def set_crossfader(self, value):
        with self.lock:
            self.crossfader = float(np.clip(value, 0.0, 1.0))

    # ==================================================
    # TRANSIZIONI
    # ==================================================

    def arm_transition(self, plan, outgoing, incoming):
        """
        Prenota una transizione. Il motore la avvia da solo, con precisione
        al campione, quando il deck uscente raggiunge plan["start_time"].

        plan: style, bars, start_time, entry_time, bpm_a, bpm_b, sync, key_ok.
        "layer": True affianca i due brani (mashup) senza fermare il primo.
        """
        if plan.get("style") not in STYLES and not plan.get("layer"):
            raise ValueError("Stile di transizione sconosciuto.")

        if plan.get("style") == "scratch" and self.is_loaded(incoming):
            plan = dict(plan, **self._scratch_sound(incoming, plan))

        with self.lock:
            if (
                outgoing == incoming
                or self.transition
                or not self.is_loaded(outgoing)
                or not self.is_loaded(incoming)
            ):
                return False

            armed = dict(plan, outgoing=outgoing, incoming=incoming)
            self.armed = armed

        self._prepare_show(armed)
        return True

    def _source(self, deck):
        grid = self.grids[deck]

        if not grid or not self.is_loaded(deck):
            return None
        return Source(
            self.decks[deck], self.stems[deck], self.trims[deck], grid,
            self.sample_rate
        )

    def _prepare_show(self, plan):
        """
        Prepara la traccia del campionatore. Serve quasi un secondo: con
        l'audio acceso lo fa in sottofondo.
        """
        if plan.get("layer") or not (
            plan.get("style") in SHOWS or plan.get("garnish")
        ):
            return

        outgoing = plan["outgoing"]
        a, b = self._source(outgoing), self._source(plan["incoming"])

        if not a or not b or plan.get("follow"):
            return

        with self.lock:
            soon = plan["start_time"] - self.positions[outgoing] < 12.0
            if soon and self.playing[outgoing] and not self.transition:
                # Sta tornando alla sua velocità: ora serve che stia ferma.
                self.rate_glide[outgoing] = 0.0
            rate = self.settled_rate(outgoing)

        def build():
            try:
                audio = build_layer(plan, a, b, rate)
            except Exception as error:
                self.events.append(("error", str(error)))
                return

            with self.lock:
                plan.update(show_audio=audio, show_rate=rate)
                state = self.transition

                if state and state["plan"] is plan:
                    # Il mix è già partito: si aggancia dov'è arrivato.
                    self._start_show(state)

        if not self.background:
            build()
        else:
            threading.Thread(target=build, daemon=True).start()

    def _start_show(self, state):
        plan = state["plan"]
        audio = plan.pop("show_audio", None)

        if audio is None:
            return

        # Se la velocità non è quella prevista, la traccia si adegua.
        rate = (
            state["show_tempo"] / plan["bpm_a"] / plan["show_rate"]
        )
        self.show = {
            "audio": audio, "rate": rate,
            "position": state["elapsed"] * self.sample_rate * rate,
            "gain": max(self.volumes), "stopping": False
        }

    def _mix_show(self, output):
        """Suona il campionatore sopra ai deck."""
        show = self.show
        frames = len(output)
        audio, start, rate = show["audio"], show["position"], show["rate"]
        points = start + np.arange(frames) * rate
        show["position"] = start + frames * rate

        if abs(rate - 1.0) < 1e-6 and abs(start - round(start)) < 1e-3:
            first = int(round(start))
            part = audio[first:first + frames]
        else:
            points = points[points < len(audio) - 2]
            left = points.astype(np.int64)
            mix = (points - left).astype(np.float32)[:, None]
            part = audio[left] * (1.0 - mix) + audio[left + 1] * mix

        target = 0.0 if show["stopping"] else max(self.volumes)
        output[:len(part)] += part * (
            self._curve(show["gain"], target, frames)[:len(part)]
            if show["gain"] != target else target
        )
        show["gain"] = target

        if show["stopping"] or show["position"] >= len(audio) - 2:
            self.show = None

    # ==================================================
    # TOCCHI SUL BRANO CHE SUONA DA SOLO
    # ==================================================

    def prepare_touch(self, deck, kind, moment):
        """Prepara un tocco che finisce a "moment" (secondi del brano)."""
        source = self._source(deck)
        built = source and build_touch(kind, source, moment)

        if not built:
            return False

        with self.lock:
            if not self._touchable(deck) or (
                self.positions[deck] * self.sample_rate >= built[0]
            ):
                return False
            self.touch = {
                "deck": deck, "kind": kind, "first": built[0],
                "audio": built[1], "stems": self.stems[deck],
                "next": None
            }
        return True

    def _touchable(self, deck):
        """Il tocco vale solo se il brano suona da solo e com'è."""
        return bool(
            self.playing[deck] and not self.playing[1 - deck]
            and self.playback_rates[deck] == 1.0
            and not self.transition and not self.loop_enabled[deck]
            and (
                not self.stems[deck] or self.stem_controls[deck]
                == self._default_stem_controls()
            )
        )

    def _apply_touch(self, deck, samples, start):
        touch = self.touch
        place = start - touch["first"]
        frames, audio = len(samples), touch["audio"]

        if place + frames <= 0:
            return samples

        expected = touch["next"]
        jumped = (
            abs(place - expected) > 2 if expected is not None
            else place > 0
        )
        stop = jumped or not self._touchable(deck) or (
            touch["stems"] is not self.stems[deck]
        )

        if stop or place >= len(audio) - 2:
            self.touch = None
            if jumped or expected is None or place >= len(audio) - 2:
                return samples

        touch["next"] = place + frames
        points = place + np.arange(frames)
        inside = (points >= 0) & (points < len(audio) - 2)
        points = np.where(inside, points, 0)
        left = points.astype(np.int64)
        mix = (points - left).astype(np.float32)[:, None]
        part = audio[left] * (1.0 - mix) + audio[left + 1] * mix
        part[~inside] = 0.0

        if stop:
            part = part * self._curve(1.0, 0.0, frames)
        return samples + part

    def _scratch_sound(self, deck, plan):
        """
        Il suono da graffiare: una sillaba con un attacco netto se ci sono
        gli stem, altrimenti il beat più forte vicino all'ingresso.
        """
        stems, trim = self.stems[deck], self.trims[deck]
        rate = self.sample_rate
        grid = self.grids[deck] or {
            "bpm": plan["bpm_b"], "first_downbeat": plan["entry_time"]
        }
        beat = 60.0 / grid["bpm"]
        beats = BeatMap(
            grid["bpm"], grid["first_downbeat"], grid.get("beats")
        )
        size, lead = int(0.3 * rate), int(0.08 * rate)

        def best(audio, first, last, offset=0.0):
            found = (0.0, 0.0, plan["entry_time"])
            start = beats.beat(first)
            for index in range(int((last - first) / beat)):
                moment = beats.time(start + index)
                begin = int((moment - offset) * rate)
                part = audio[max(0, begin):begin + size]
                if begin < lead or len(part) < size:
                    continue
                level = float(np.sqrt(np.mean(part ** 2)))
                before = float(np.sqrt(np.mean(
                    audio[begin - lead:begin] ** 2
                )))
                found = max(found, (level - before, level, moment))
            return found[1] * trim, found[2]

        voice = False
        entry = plan["entry_time"]

        if stems:
            level, moment = best(
                stems["vocals"], grid["first_downbeat"],
                0.6 * self.get_duration(deck)
            )
            voice = level > 0.05

        if not voice:
            begin = max(0, int((entry - 1.0) * rate))
            end = int((entry + 33 * beat) * rate)
            audio = (
                sum(part[begin:end] for part in stems.values()) if stems
                else self.decks[deck][begin:end]
            )
            level, moment = best(
                audio, entry, entry + 32 * beat, begin / rate
            )

        return {
            "scratch_voice": voice,
            "scratch_time": moment,
            "scratch_gain": float(np.clip(
                0.18 / max(level, 1e-3), 0.6, 2.0
            ))
        }

    def disarm(self):
        with self.lock:
            self.armed = None

    def _begin_transition(self, late=0.0):
        plan = self.armed
        self.armed = None
        out, inc = plan["outgoing"], plan["incoming"]

        tempo = plan["bpm_a"] * self.playback_rates[out]
        rate = tempo / plan["bpm_b"] if plan.get("sync") else 1.0
        duration = plan["bars"] * 240.0 / tempo
        incoming_at = (
            0.0 if plan.get("layer")
            else INCOMING_AT.get(plan["style"], 0.0)
        )

        follow = plan.get("follow") and self.grids[out] and self.grids[inc]
        lead_map = self._beat_map(out) if follow else None
        ride = None

        self.touch = None

        if follow and not plan.get("layer"):
            # La durata segue i beat veri del brano uscente.
            begin = lead_map.beat(plan["start_time"])
            duration = (
                lead_map.time(begin + 4 * plan["bars"]) - plan["start_time"]
            ) / self.playback_rates[out]

        if plan.get("style") == "tempo_ride":
            ride = TempoRide(plan["bars"], tempo, plan["bpm_b"])
            tempo = ride.meeting
            rate = tempo / plan["bpm_b"]
            duration = ride.duration

        # Lo scratch usa il nuovo brano già prima del suo vero ingresso.
        scratch = plan["style"] == "scratch" if "style" in plan else False
        cue_at = incoming_at * duration if scratch else None
        incoming_at = 0.0 if scratch else incoming_at

        self.playing[inc] = False
        self._reset_loop(inc)
        self.rate_glide = [0.0, 0.0]
        self.pitches[inc] = 2.0 ** (plan.get("pitch", 0.0) / 12.0)
        self.pitch_glide[inc] = 0.0
        # Accelerare un brano ne sposta anche l'intonazione: se i due
        # devono suonare intonati va tenuta ferma.
        self.key_lock[inc] = bool(
            ride or plan.get("pitch") or plan.get("keep_key")
        )

        if ride:
            self.key_lock[out] = True
            # Un loop acceso a mano impedirebbe di seguire il tempo.
            self._reset_loop(out)

        self.playback_rates[inc] = rate
        self.positions[inc] = plan["entry_time"]
        self.set_echo_bpm(out, tempo)
        self.set_echo_bpm(inc, tempo)

        self.link = None

        if follow:
            follow_map = self._beat_map(inc)
            begin = lead_map.beat(plan["start_time"])
            self.link = {
                "leader": out,
                "follower": inc,
                "lead_map": lead_map,
                "follow_map": follow_map,
                # Beat in cui il secondo brano entra.
                "lead_beat": begin + (2 * plan["bars"] if ride else 0),
                "follow_beat": follow_map.beat(plan["entry_time"]),
                "ratio": plan["beat_ratio"],
                "begin": begin
            }

        if scratch:
            self.positions[inc] = plan.get(
                "scratch_time", plan["entry_time"]
            )
        elif incoming_at == 0.0:
            self.positions[inc] += late * rate

        self.transition = {
            "plan": plan,
            "outgoing": out,
            "incoming": inc,
            "duration": duration,
            "elapsed": late,
            "incoming_at": ride.ramp if ride else incoming_at * duration,
            "ride": ride,
            # Istante in cui il brano graffiato riparte dal punto giusto.
            "cue_at": cue_at,
            "incoming_started": False,
            "tempo": tempo,
            "show_tempo": plan["bpm_a"] * self.playback_rates[out],
            "origin": (
                self.positions[out] - late * self.playback_rates[out]
            ),
            "start_crossfader": self.crossfader,
            "target_crossfader": 0.5 if plan.get("layer") else float(inc)
        }
        self._start_show(self.transition)
        self.events.append(("started", plan))

    def _update_transition(self, frames):
        """Automazioni al termine del prossimo tratto di campioni."""
        state = self.transition
        plan = state["plan"]
        out, inc = state["outgoing"], state["incoming"]

        if (
            not state["incoming_started"]
            and state["elapsed"] >= state["incoming_at"] - 1e-5
        ):
            state["incoming_started"] = True
            self._start_deck(inc)

        if (
            state["cue_at"] is not None
            and state["elapsed"] >= state["cue_at"] - 1e-5
        ):
            # Il cursore è chiuso: il salto non si sente.
            state["cue_at"] = None
            self.positions[inc] = plan["entry_time"]
            self._start_deck(inc)

        before = state["elapsed"]
        state["elapsed"] += frames / self.sample_rate
        progress = min(1.0, state["elapsed"] / state["duration"])
        ride = state["ride"]

        if ride:
            # I beat scorrono a velocità variabile: contano le battute.
            beats = ride.beats_at(state["elapsed"])
            self.playback_rates[out] = (
                (beats - ride.beats_at(before)) * 60.0 / plan["bpm_a"]
                / (state["elapsed"] - before)
            )
            progress = min(1.0, beats / ride.beats)

            if self.link:
                # Anche il brano uscente ha un tempo che varia.
                target = self.link["lead_map"].time(
                    self.link["begin"] + beats
                )
                self.playback_rates[out] = float(np.clip(
                    (target - self.positions[out])
                    / (state["elapsed"] - before), 0.8, 1.25
                ))
        elif self.link and not (
            plan.get("layer") or self.link.get("looped")
            or any(self.loop_enabled)
        ):
            beats = self.link["lead_map"].beat(
                self.positions[out]
                + frames / self.sample_rate * self.playback_rates[out]
            ) - self.link["begin"]
            progress = min(1.0, max(0.0, beats / (4.0 * plan["bars"])))

        self.crossfader = (
            state["start_crossfader"]
            + (state["target_crossfader"] - state["start_crossfader"])
            * progress
        )

        if plan.get("layer"):
            return

        self.auto[out], self.auto[inc] = automate(plan, progress)
        beats = self.auto[out]["loop_beats"]

        if beats:
            self.loop_enabled[out] = True
            self.loop_start[out] = state["origin"]
            self.loop_end[out] = (
                state["origin"] + beats * 60.0 / plan["bpm_a"]
            )

    def _finish_transition(self):
        state = self.transition
        plan = state["plan"]
        out, inc = state["outgoing"], state["incoming"]

        self.transition = None
        self.crossfader = state["target_crossfader"]

        if not plan.get("layer"):
            self.playing[out] = False
            self._tail[out] = None
            self.auto[out] = dict(NEUTRAL)
            self.auto[inc] = dict(NEUTRAL)
            self._reset_loop(out)
            self._reset_rate(out)
            self.effects[out] = {"echo": False, "filter": False}
            self.eq[out] = {"bass": 1.0, "mid": 1.0, "high": 1.0}

            # Il nuovo brano torna alla sua velocità in 16 battute.
            self._start_glides(inc, state["tempo"])

        self.events.append(("completed", plan))

    def cancel_transition(self):
        with self.lock:
            if not self.transition:
                return

            state = self.transition
            self.transition = None
            self.link = None
            if self.show:
                self.show["stopping"] = True
            self._reset_loop(state["outgoing"])

            if state["ride"] or self.pitches != [1.0, 1.0]:
                if not state["incoming_started"]:
                    self._reset_rate(state["incoming"])

                # Chi resta in ascolto torna piano alla sua velocità.
                for deck in (0, 1):
                    self._start_glides(deck, state["tempo"])

            self.auto = [dict(NEUTRAL), dict(NEUTRAL)]
            self.events.append(("cancelled", state["plan"]))

    def _cancel_transition_if_deck(self, deck):
        # Le transizioni coinvolgono sempre entrambi i deck.
        self.armed = None

        if self.transition:
            self.cancel_transition()

    def get_transition_status(self):
        with self.lock:
            if self.transition:
                state = self.transition
                return {
                    "active": True,
                    "progress": min(
                        1.0, state["elapsed"] / state["duration"]
                    ),
                    "duration": state["duration"],
                    "outgoing": state["outgoing"],
                    "incoming": state["incoming"],
                    "plan": state["plan"],
                    "status": "running"
                }

            return {
                "active": False,
                "progress": 0.0,
                "plan": self.armed,
                "status": "armed" if self.armed else "idle"
            }

    # ==================================================
    # RENDER
    # ==================================================

    def _next_event(self, frames):
        """
        Campioni prima del prossimo evento: il blocco viene diviso lì,
        così ingressi e tagli cadono esattamente sul beat.
        """
        if self.transition:
            state = self.transition
            half = 0.5 / self.sample_rate

            if state["elapsed"] >= state["duration"] - half:
                self._finish_transition()
                return self._next_event(frames)

            limits = [state["duration"], state["incoming_at"]]

            if state["cue_at"] is not None:
                # I gesti della mano sono più rapidi di un blocco.
                limits.append(state["cue_at"])
                frames = min(frames, self.SCRATCH_STEP)

            if state["plan"].get("style") in SHOWS:
                # Tagli secchi: le curve si seguono da vicino.
                frames = min(frames, 2 * self.SCRATCH_STEP)

            waits = [
                int(round((limit - state["elapsed"]) * self.sample_rate))
                for limit in limits
                if limit - state["elapsed"] > half
            ]
            return max(1, min(waits + [frames]))

        if self.armed and self.playing[self.armed["outgoing"]]:
            out = self.armed["outgoing"]
            rate = self.playback_rates[out]
            missing = (
                self.armed["start_time"] - self.positions[out]
            ) / rate
            wait = int(round(missing * self.sample_rate))

            if wait <= 0:
                # In ritardo: recupera restando in fase con la battuta.
                bar = 240.0 / (self.armed["bpm_a"] * rate)
                self._begin_transition(late=max(0.0, -missing) % bar)
                return self._next_event(frames)

            return min(frames, wait)

        return frames

    def _deck_gain(self, deck):
        state = self.transition

        if state and not state["plan"].get("layer"):
            gain = self.auto[deck]["gain"]
        elif deck == 0:
            gain = float(np.cos(self.crossfader * np.pi / 2.0))
        else:
            gain = float(np.sin(self.crossfader * np.pi / 2.0))

        return gain * self.volumes[deck]

    def render(self, frames):
        """Genera i prossimi campioni (usato anche nei test offline)."""
        monitor = self.monitor

        if monitor is not None and self._heard is monitor:
            return monitor.render(frames)

        if monitor is None and self._heard is None:
            return self._render_mix(frames)

        # Passaggio tra musica e anteprima senza scatti.
        fade = np.linspace(0.0, 1.0, frames, dtype=np.float32)[:, None]
        old = (self._heard.render if self._heard else self._render_mix)(
            frames
        )
        new = (monitor.render if monitor else self._render_mix)(frames)
        self._heard = monitor
        return old * (1.0 - fade) + new * fade

    def _render_mix(self, frames):
        output = np.zeros((frames, 2), dtype=np.float32)

        with self.lock:
            done = 0

            while done < frames:
                size = self._next_event(frames - done)

                if self.transition:
                    self._update_transition(size)
                if self.link:
                    self._follow(size)

                part = output[done:done + size]

                for deck in (0, 1):
                    samples = self._process_deck(
                        deck, size, self._deck_gain(deck)
                    )
                    if samples is not None:
                        part += samples
                        self.levels[deck] = max(
                            self.levels[deck], float(np.abs(samples).max())
                        )

                if self.show:
                    self._mix_show(part)

                done += size

            output *= self._curve(
                self._master_gain, self.master_volume, frames
            )
            self._master_gain = self.master_volume

        output = self._limit(output)
        self.levels[2] = max(self.levels[2], float(np.abs(output).max()))
        return output

    def _limit(self, output):
        """Limiter: due brani insieme non distorcono."""
        frames = len(output)
        peak = float(np.abs(output).max())
        target = min(1.0, 0.95 / peak) if peak > 0 else 1.0
        # Interviene subito, rilascia gradualmente.
        target = min(target, self._limiter + 0.5 * frames / self.sample_rate)

        if target < self._limiter:
            curve = np.full(frames, target, dtype=np.float32)
            size = min(128, frames)
            curve[:size] = np.linspace(self._limiter, target, size)
            output *= curve[:, None]
        else:
            output *= self._curve(self._limiter, target, frames)

        self._limiter = target
        return np.clip(output, -1.0, 1.0, out=output)

    def _audio_callback(self, outdata, frames, time_info, status):
        try:
            outdata[:] = self.render(frames)
        except Exception as error:
            # Un errore non deve chiudere lo stream audio.
            outdata[:] = 0
            self.events.append(("error", str(error)))

    # ==================================================
    # CHIUSURA
    # ==================================================

    def close(self):
        with self.lock:
            self.disarm()
            self.cancel_transition()
            self.playing = [False, False]

        if self.output:
            self.output.close()
