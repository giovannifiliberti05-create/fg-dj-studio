"""
Note realmente suonate da un brano.

Il nome della tonalità è spesso ambiguo (soprattutto nel rap): per sapere
se due brani stanno bene insieme si confronta quanto suona ciascuna delle
12 note.
"""

import numpy as np
import soundfile as sf

# Cinque estratti bastano: la stessa armonia torna per tutto il brano.
EXCERPTS = (0.15, 0.3, 0.45, 0.6, 0.75)
SECONDS = 20
SIZE = 16384


def _profile(signal, rate):
    window = np.hanning(SIZE)
    spectrum = np.zeros(SIZE // 2 + 1)

    for start in range(0, len(signal) - SIZE, SIZE):
        spectrum += np.abs(np.fft.rfft(signal[start:start + SIZE] * window))

    frequency = np.fft.rfftfreq(SIZE, 1.0 / rate)
    useful = (frequency > 60) & (frequency < 2000)
    note = np.round(12 * np.log2(frequency[useful] / 261.63)).astype(int)
    notes = np.zeros(12)
    np.add.at(notes, note % 12, spectrum[useful])
    notes -= notes.mean()
    size = np.linalg.norm(notes)
    return notes / size if size > 1e-6 else notes


def note_profile(signal, rate):
    """12 numeri, da Do a Si: quanto pesa ogni nota rispetto alla media."""
    length = SECONDS * rate
    total = sum(
        _profile(signal[int(place * len(signal)):][:length], rate)
        for place in EXCERPTS
    )
    return _rounded(total)


def read_notes(paths):
    """Come note_profile, leggendo dal disco solo gli estratti."""
    total = np.zeros(12)

    for place in EXCERPTS:
        mixed = 0.0

        for path in paths:
            with sf.SoundFile(str(path)) as source:
                rate = source.samplerate
                source.seek(int(place * source.frames))
                part = source.read(SECONDS * rate, always_2d=True)

            part = part.mean(axis=1)
            size = len(part) if np.isscalar(mixed) else min(
                len(part), len(mixed)
            )
            mixed = part[:size] + (
                mixed if np.isscalar(mixed) else mixed[:size]
            )

        total += _profile(mixed, rate)

    return _rounded(total)


def _rounded(total):
    size = float(np.linalg.norm(total))
    return [round(float(v / size), 4) for v in total] if size > 1e-6 else None


def agreement(notes_a, notes_b, shift=0):
    """Intesa (-1..1) fra due brani, spostando il secondo di "shift"."""
    return sum(
        value * notes_b[(index - shift) % 12]
        for index, value in enumerate(notes_a)
    )
