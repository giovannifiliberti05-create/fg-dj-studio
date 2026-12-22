"""
Beat di un brano suonato dal vivo, che accelera e rallenta.

Prima si segue il tempo del brano nel corso dei minuti, poi si cerca la
catena di beat che cade meglio sugli attacchi, infine la si smussa: resta
l'andamento del batterista, non le sue piccole imprecisioni.
"""

import numpy as np

# Quanto il tempo può allontanarsi dalla media del brano.
RANGE = 0.12
STEP = 0.0025
WINDOW = 12.0


class BeatMap:
    """
    Corrispondenza fra secondi e beat. Senza elenco di beat il tempo è
    costante; con l'elenco segue il batterista. Il beat 0 è "first".
    """

    def __init__(self, bpm, first, beats=None):
        self.first = first
        self.length = 60.0 / bpm
        self.beats = None if beats is None else np.asarray(beats, dtype=float)

    def time(self, beat):
        if self.beats is None:
            return self.first + beat * self.length

        last = len(self.beats) - 1
        index = int(min(max(np.floor(beat), 0), last - 1))
        here = self.beats[index]
        return float(
            here + (beat - index) * (self.beats[index + 1] - here)
        )

    def beat(self, seconds):
        if self.beats is None:
            return (seconds - self.first) / self.length

        last = len(self.beats) - 1
        index = int(np.searchsorted(self.beats, seconds, "right")) - 1
        index = min(max(index, 0), last - 1)
        here = self.beats[index]
        return float(
            index + (seconds - here) / (self.beats[index + 1] - here)
        )


def _tempo_path(onset, rate, bpm):
    """Tempo istante per istante: [(secondi)], [(bpm)]."""
    tempos = bpm * np.arange(1.0 - RANGE, 1.0 + RANGE + STEP / 2, STEP)
    size = int(WINDOW * rate)
    window = np.hanning(size)
    padded = np.pad(onset - onset.mean(), size // 2)
    starts = np.arange(0, len(onset), int(rate))
    clock = np.arange(size) / rate
    # Il beat e la sua metà: insieme danno un picco più nitido.
    waves = [
        np.exp(-2j * np.pi * np.outer(tempos * factor / 60.0, clock))
        for factor in (1, 2)
    ]
    scores = []

    for start in starts:
        part = padded[start:start + size] * window
        level = np.abs(part).sum() + 1e-9
        scores.append(sum(np.abs(wave @ part) for wave in waves) / level)

    scores = np.array(scores)
    # Il tempo cambia per gradi: al più di qualche decimo di BPM al secondo.
    distance = np.subtract.outer(np.arange(len(tempos)), np.arange(len(tempos)))
    cost = 0.004 * distance ** 2
    total, back = scores[0], []

    for row in scores[1:]:
        table = total[:, None] - cost
        back.append(table.argmax(axis=0))
        total = table.max(axis=0) + row

    index = int(total.argmax())
    path = [index]

    for row in reversed(back):
        index = int(row[index])
        path.append(index)

    return starts / rate, tempos[path[::-1]]


def _chain(onset, rate, times, tempos):
    """Catena di attacchi forti distanziati secondo il tempo del momento."""
    frames = np.arange(len(onset))
    periods = 60.0 * rate / np.interp(frames / rate, times, tempos)
    strength = onset / (onset.std() + 1e-9)
    total = strength.copy()
    back = np.full(len(onset), -1)

    for frame in frames:
        period = periods[frame]
        low, high = int(frame - 1.25 * period), int(frame - 0.8 * period)

        if low < 0:
            continue

        gaps = frame - np.arange(low, high + 1)
        score = total[low:high + 1] - 400.0 * np.log(gaps / period) ** 2
        best = int(score.argmax())
        total[frame] = strength[frame] + score[best]
        back[frame] = low + best

    last = len(onset) - int(1.5 * periods[-1])
    frame = last + int(total[last:].argmax())
    beats = [frame]

    while back[frame] >= 0:
        frame = back[frame]
        beats.append(frame)

    return np.array(beats[::-1]) / rate


def _smooth(beats, reach=8):
    """Retta locale su 8 beat per lato, che pesa meno i beat lontani."""
    index = np.arange(len(beats))
    result = np.empty(len(beats))

    for i in index:
        a, b = max(0, i - reach), min(len(beats), i + reach + 1)
        x, y = index[a:b] - i, beats[a:b]
        weight = (1.0 - (np.abs(x) / (reach + 1)) ** 3) ** 1.5

        # Un beat preso male non deve spostare gli altri.
        for _ in range(3):
            slope, value = np.polyfit(x, y, 1, w=np.sqrt(weight))
            error = np.abs(y - value - slope * x)
            limit = 2.5 * np.median(error) + 0.004
            weight = weight * np.where(error > limit, 0.05, 1.0)

        result[i] = value

    return result


def adjust_beats(onset, rate, bpm, first, duration):
    """
    Beat di un brano a tempo costante ma con piccoli salti (parti montate
    fuori griglia): sposta i beat al più di 70 ms, seguendo gli attacchi.
    """
    beat = 60.0 / bpm
    beats = np.arange(first, duration, beat)
    clock = np.arange(len(onset)) / rate
    offsets = np.arange(-0.07, 0.0701, 0.002)
    places, found = [], []

    for start in range(0, len(beats) - 16, 8):
        part = beats[start:start + 16]
        scores = np.array([
            np.interp(part + offset, clock, onset).mean()
            for offset in offsets
        ])
        inside = (clock >= part[0]) & (clock < part[-1])
        best = int(scores.argmax())

        # Solo colpi netti, e non al bordo: lì è un'altra figura ritmica.
        if 0 < best < len(offsets) - 1 and (
            scores[best] > 2.0 * onset[inside].mean()
        ):
            places.append(part.mean())
            found.append(offsets[best])

    if len(found) < 4:
        return beats

    padded = np.pad(found, 2, mode="edge")
    calm = [np.median(padded[i:i + 5]) for i in range(len(found))]
    return beats + np.interp(beats, places, calm)


def track_beats(onset, rate, bpm, duration):
    """
    Restituisce (beat in secondi, fiducia 0..1 per ciascun beat). La
    fiducia è bassa dove manca un ritmo chiaro.
    """
    onset = np.asarray(onset, dtype=float)
    times, tempos = _tempo_path(onset, rate, bpm)
    beats = _smooth(_chain(onset, rate, times, tempos))

    # Si può essere agganciata al levare: vince chi ha gli attacchi forti.
    halves = (beats[1:] + beats[:-1]) / 2
    clock = np.arange(len(onset)) / rate

    if np.interp(halves, clock, onset).mean() > (
        np.interp(beats, clock, onset).mean()
    ):
        beats = halves

    # Prolunga fino all'inizio e alla fine del brano.
    first, last = beats[1] - beats[0], beats[-1] - beats[-2]
    before = np.arange(beats[0] - first, 0.0, -first)[::-1]
    after = np.arange(beats[-1] + last, duration, last)
    beats = np.concatenate((before, beats, after))

    # Quanto gli attacchi cadono sui beat, rispetto al resto del suono.
    frames = np.arange(len(onset))
    grid = beats[:, None] + np.linspace(0, 1, 16, endpoint=False) * np.append(
        np.diff(beats), last
    )[:, None]
    levels = np.interp(grid * rate, frames, onset)
    kernel = np.ones(16)
    hit = np.convolve(
        np.maximum(levels[:, 0], levels[:, 8] * 0.7), kernel, "same"
    )
    rest = np.convolve(levels.mean(axis=1), kernel, "same")
    contrast = hit / (rest + 1e-9)
    loud = np.convolve(levels.mean(axis=1), kernel / 16, "same") > (
        0.35 * onset.mean()
    )
    trust = np.clip((contrast - 1.1) / 0.8, 0.0, 1.0) * loud
    return beats, trust
