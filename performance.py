"""
Campionatore del DJ: rimonta pezzetti veri dei due brani (voci tagliuzzate,
rullate, rewind, risucchi) e aggiunge salite e colpi sul drop.

Per ogni transizione prepara in anticipo una traccia in più, allineata al
campione con i beat: il motore audio la suona sopra ai deck, che intanto
seguono le curve in transitions.py. Nello stesso modo prepara i "tocchi" da
fare mentre un brano suona da solo.
"""

import math

import numpy as np

from scipy.signal import butter, fftconvolve, sosfilt

from beat_tracker import BeatMap
from transitions import INCOMING_AT, SHOWS, SWAP_AT, TempoRide, drop_point


TAIL = 4.0            # secondi di code oltre la fine della transizione
STEMS = ("vocals", "drums", "bass", "other")
# Dove cadono i pezzetti di voce in due battute: (beat, pezzo, durata).
CHOPS = (
    ((0, 0, 1), (1.5, 0, .5), (2, 0, .5), (3, 1, 1),
     (4, 0, 1), (5.5, 0, .5), (6, 0, .5), (6.5, 0, .5), (7, 1, 1)),
    ((0, 0, .75), (.75, 0, .75), (1.5, 0, .5), (2, 1, 1.5),
     (4, 0, .75), (4.75, 0, .75), (5.5, 0, .5), (6, 2, 2)),
    ((0, 0, .5), (.5, 0, .5), (1, 1, 1), (2.5, 0, .5), (3, 1, 1),
     (4, 0, .5), (4.5, 0, .5), (5, 1, 1), (6, 2, 1), (7, 3, 1)),
    ((0, 0, 1.5), (1.5, 1, .5), (2, 0, .25), (2.25, 0, .25),
     (2.5, 0, .5), (3, 0, 1), (4, 0, 1.5), (5.5, 1, .5), (6, 2, 2)),
)
# Rullata prima del drop: (beat prima della fine, passo in beat).
ROLL = ((8, 1.0), (4, .5), (2, .25), (1, .125))

_filters = {}


def _pass(audio, frequency, kind, rate):
    key = (frequency, kind, rate)

    if key not in _filters:
        _filters[key] = butter(
            2, frequency, kind, fs=rate, output="sos"
        ).astype(np.float32)
    return sosfilt(_filters[key], audio, axis=0).astype(np.float32)


def _edges(part, rate, fade_in=0.002, fade_out=0.008):
    """Bordi morbidi: un taglio non deve mai fare "tic"."""
    part = np.array(part, dtype=np.float32)
    first = min(len(part) // 2, int(fade_in * rate))
    last = min(len(part) // 2, int(fade_out * rate))

    if first:
        part[:first] *= np.linspace(0, 1, first, dtype=np.float32)[:, None]
    if last:
        part[-last:] *= np.linspace(1, 0, last, dtype=np.float32)[:, None]
    return part


def _speed(part, factor):
    """Più veloce e più acuto (o il contrario), come un campionatore."""
    if abs(factor - 1.0) < 1e-4 or len(part) < 4:
        return part

    points = np.arange(0, len(part) - 1, factor)
    left = points.astype(int)
    mix = (points - left).astype(np.float32)[:, None]
    return part[left] * (1 - mix) + part[left + 1] * mix


def _rms(audio):
    return float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0


class Source:
    """Un brano visto dal campionatore: tempo in secondi, volume pari."""

    def __init__(self, audio, stems, trim, grid, rate):
        self.audio, self.stems = audio, stems
        self.trim, self.rate = trim, rate
        self.map = BeatMap(
            grid["bpm"], grid["first_downbeat"], grid.get("beats")
        )
        self.length = len(stems["vocals"] if stems else audio)

    def read(self, start, seconds, parts=STEMS):
        """Il suono da "start", silenzio fuori dal brano."""
        count = max(1, int(round(seconds * self.rate)))
        first = int(round(start * self.rate))
        result = np.zeros((count, 2), dtype=np.float32)
        low, high = max(0, first), min(self.length, first + count)

        if high > low:
            place = slice(low - first, high - first)
            if self.stems:
                for name in parts:
                    result[place] += self.stems[name][low:high]
            else:
                result[place] = self.audio[low:high]
        return result * self.trim

    def hook(self, near, beats=64):
        """
        La frase cantata più riconoscibile dopo "near": attacco netto dopo
        un respiro e voce piena nei beat seguenti. Restituisce i secondi
        esatti dell'attacco, oppure None.
        """
        beat = self.map.beat(max(0.0, near))
        first = math.ceil(beat)
        start = self.map.time(first - 1)
        voice = self.read(
            start, self.map.time(first + beats) - start, ("vocals",)
        ).mean(axis=1)

        if not self.stems:
            # Il brano intero: conta la zona in cui sta la voce.
            voice = _pass(_pass(
                voice, 350, "highpass", self.rate
            ), 3000, "lowpass", self.rate)
        size = self.rate // 100
        count = len(voice) // size

        if count < 100:
            return None

        level = np.sqrt(np.mean(
            voice[:count * size].reshape(count, size) ** 2, axis=1
        ))
        best = (0.0, None)

        for index in range(beats - 4):
            begin = int((self.map.time(first + index) - start) * 100)
            end = int((self.map.time(first + index + 4) - start) * 100)
            # La sillaba può cadere poco prima o poco dopo il beat.
            zone = range(max(8, begin - 8), min(count - 5, begin + 14))
            if not len(zone):
                continue
            moment = max(
                zone, key=lambda i: level[i:i + 5].mean()
                - 1.5 * level[i - 8:i - 1].mean()
            )
            attack = (
                level[moment:moment + 12].mean()
                - level[moment - 8:moment - 1].mean()
            )
            body = level[begin:end].mean()
            score = attack + 0.6 * body
            if attack > 0.02 and score > best[0]:
                best = (score, start + max(0, moment - 1) / 100.0)

        return best[1]


class Composer:
    """La traccia in più, scritta in beat dall'inizio della transizione."""

    def __init__(self, a, b, plan, tempo, seconds, clock=None):
        self.a, self.b, self.plan = a, b, plan
        self.rate = a.rate
        self.beat = 60.0 / tempo
        self.clock = clock or (lambda beat: beat * self.beat)
        self.random = np.random.default_rng(plan.get("seed", 0))
        self.dry = np.zeros(
            (int((seconds + TAIL) * self.rate), 2), dtype=np.float32
        )
        self.wet = np.zeros_like(self.dry)
        self.out_rate = tempo / plan["bpm_a"]
        self.shift = 2.0 ** (plan.get("chop_shift", 0) / 12.0)

    # ---- mattoni ----

    def put(self, beat, part, gain=1.0, echo=0.0, pan=0.0):
        self.put_at(self.clock(beat), part, gain, echo, pan)

    def put_at(self, seconds, part, gain=1.0, echo=0.0, pan=0.0):
        first = int(round(seconds * self.rate))

        if first < 0:
            part, first = part[-first:], 0

        part = part[:max(0, len(self.dry) - first)] * gain

        if pan:
            part = part * np.array(
                [min(1, 1 - pan), min(1, 1 + pan)], dtype=np.float32
            )

        self.dry[first:first + len(part)] += part
        if echo:
            self.wet[first:first + len(part)] += part * echo

    def from_a(self, beat, beats, parts=STEMS):
        """Il brano che esce, com'è in quel beat della transizione."""
        part = self.a.read(
            self.plan["start_time"] + beat * self.beat * self.out_rate,
            beats * self.beat * self.out_rate, parts
        )
        return _speed(part, self.out_rate)

    def phrase(self, source, near, shift=1.0):
        """Quattro beat di voce, tagliati in quattro pezzi da un beat."""
        start = source.hook(near)

        if start is None:
            return None

        step = source.map.length
        # Un brano a tempo doppio o mezzo: conta il beat di chi ascolta.
        while step > 1.45 * self.beat:
            step /= 2
        while step < 0.69 * self.beat:
            step *= 2
        size = int(self.beat * 2 * self.rate)
        pieces = [
            _speed(source.read(
                start + index * step, 2 * self.beat * shift, ("vocals",)
            ), shift)[:size]
            for index in range(4)
        ]
        if not source.stems:
            # Senza stem si tengono solo voce e strumenti: niente bassi.
            pieces = [
                _pass(piece, 300, "highpass", self.rate) for piece in pieces
            ]
        level = _rms(np.concatenate(pieces[:2]))

        if level < 0.012:
            return None
        gain = min(3.0, 0.16 / level)
        return [
            _pass(piece * gain, 160, "highpass", self.rate)
            for piece in pieces
        ]

    def chops(self, first, last, pieces, gain=1.0, echo=0.25, pattern=None):
        """La frase rimontata a ritmo tra due beat."""
        if not pieces:
            return

        pattern = CHOPS[
            self.random.integers(len(CHOPS)) if pattern is None else pattern
        ]
        start = first

        while start < last - 1e-6:
            for beat, piece, length in pattern:
                if start + beat >= last - 1e-6:
                    break
                size = int(length * self.beat * self.rate)
                side = 0.35 * (-1) ** int(beat * 2) if length < 1 else 0.0
                self.put(
                    start + beat, _edges(pieces[piece][:size], self.rate),
                    gain, echo if length >= 1 else echo * 0.4, side
                )
            start += 8

    def roll(self, end, sound, gain=1.0, beats=8, rise=5.0):
        """
        Pezzetto ripetuto sempre più fitto e più acuto, svuotato dei bassi:
        la tensione prima del drop.
        """
        for index, (before, step) in enumerate(ROLL):
            if before > beats:
                continue
            until = ROLL[index + 1][0] if index + 1 < len(ROLL) else 0

            for place in np.arange(before, until, -step):
                share = 1.0 - place / beats
                part = _speed(sound, 2.0 ** (rise * share ** 2 / 12.0))
                part = _edges(
                    part[:int(step * self.beat * self.rate)], self.rate
                )
                part = part * (1 - share) + share * _pass(
                    part, 500, "highpass", self.rate
                )
                self.put(end - place, part, gain * (0.7 + 0.45 * share))

    def snares(self, end, beats=8, gain=0.36):
        """Rullante del nuovo brano (o di questo), in crescendo."""
        sound = self.snare()

        if sound is None:
            return

        for before, until, step in (
            (8, 4, 1.0), (4, 2, .5), (2, .5, .25)
        ):
            if before > beats:
                continue
            for place in np.arange(before, until, -step):
                share = 1.0 - place / beats
                self.put(
                    end - place,
                    _edges(sound[:int(
                        max(step, .5) * self.beat * self.rate
                    )], self.rate, 0.0005, 0.03),
                    gain * (0.35 + 0.65 * share),
                    pan=0.2 * (-1) ** int(place / step)
                )

    def snare(self):
        """Il colpo più secco sui beat 2 e 4."""
        best = (0.03, None)

        for source, near in (
            (self.b, self.plan["entry_time"]),
            (self.a, self.plan["start_time"])
        ):
            if not source.stems:
                continue
            first = 4 * round(source.map.beat(near) / 4)
            for beat in range(first + 1, first + 32, 2):
                part = source.read(source.map.time(beat), 0.22, ("drums",))
                bright = _pass(part, 1500, "highpass", self.rate)
                level = _rms(bright[:self.rate // 12])
                if level > best[0]:
                    best = (level, bright * min(4.0, 0.22 / level))
            if best[1] is not None:
                return best[1]
        return None

    def noise(self, beats, rising=True):
        """Fruscio che sale e si schiarisce (o scende dopo il drop)."""
        count = int(beats * self.beat * self.rate)
        base = self.random.standard_normal((count, 2)).astype(np.float32)
        place = np.linspace(0, 1, count, dtype=np.float32)
        place = place if rising else 1 - place
        result = np.zeros_like(base)
        bands = (300, 700, 1600, 3500, 7500, 15000)

        for index, (low, high) in enumerate(zip(bands, bands[1:])):
            center = index / (len(bands) - 2)
            weight = np.exp(-((place - center) / 0.24) ** 2)
            result += _pass(_pass(
                base, low, "highpass", self.rate
            ), high, "lowpass", self.rate) * weight[:, None]

        return _edges(
            result * (place ** 2)[:, None] * 0.42, self.rate, .01, .01
        )

    def riser(self, end, beats, gain=1.0):
        self.put(end - beats, self.noise(beats), gain)

    def impact(self, beat, gain=1.0):
        """Botta sul drop: sub che scende e piatto che si spegne."""
        seconds = np.arange(int(2.2 * self.rate)) / self.rate
        phase = 2 * np.pi * np.cumsum(
            36 + 74 * np.exp(-seconds * 16)
        ) / self.rate
        low = np.sin(phase) * np.exp(-seconds * 3.4) * 0.34
        crash = _pass(self.random.standard_normal(
            (len(seconds), 2)
        ).astype(np.float32), 4200, "highpass", self.rate)
        crash *= (0.13 * np.exp(-seconds * 2.3)).astype(
            np.float32
        )[:, None]
        self.put(beat, _edges(
            crash + low.astype(np.float32)[:, None], self.rate, .001, .3
        ), gain)

    def suck(self, end, source, moment, beats=4, gain=0.6):
        """
        Risucchio: il riverbero dell'attacco che sta per arrivare, suonato
        al contrario, porta dritto al drop.
        """
        part = source.read(moment, 0.35)
        part = _pass(part, 250, "highpass", self.rate)
        size = int(beats * self.beat * self.rate)
        seconds = np.arange(size) / self.rate
        room = self.random.standard_normal((size, 2)).astype(np.float32)
        room *= np.exp(-seconds * 5.0 / max(.5, seconds[-1])).astype(
            np.float32
        )[:, None]
        wash = np.stack([
            fftconvolve(part[:, i], room[:, i])[:size] for i in (0, 1)
        ], axis=1).astype(np.float32)
        level = np.abs(wash).max() or 1.0
        self.put(end - beats, _edges(
            wash[::-1] / level * 0.45, self.rate, .05, .004
        ), gain)

    def rewind(self, end, beats=4, gain=0.95):
        """Il disco tirato indietro: le ultime battute a ritroso, veloci."""
        size = int(beats * self.beat * self.rate)
        x = np.linspace(0, 1, size)
        # La mano parte, accelera e rallenta.
        speed = 7.0 * np.sin(np.pi * np.minimum(1, x * 1.02)) ** 0.7 + 0.2
        path = np.cumsum(speed)
        span = int(path[-1]) + 4
        part = self.a.read(
            self.plan["start_time"]
            + (end - beats) * self.beat * self.out_rate - span / self.rate,
            span / self.rate
        )[::-1]
        points = np.minimum(path, len(part) - 2)
        left = points.astype(int)
        mix = (points - left).astype(np.float32)[:, None]
        sound = part[left] * (1 - mix) + part[left + 1] * mix
        self.put(end - beats, _edges(sound, self.rate, .004, .05), gain, .2)

    def finish(self):
        """Somma l'eco (tre quarti di beat, da un lato all'altro)."""
        result = self.dry
        step = int(0.75 * self.beat * self.rate)

        if np.any(self.wet):
            wet = _pass(self.wet, 350, "highpass", self.rate)
            for repeat in range(1, 7):
                offset = step * repeat
                if offset >= len(result):
                    break
                side = np.array(
                    [1.0, .45] if repeat % 2 else [.45, 1.0],
                    dtype=np.float32
                )
                result[offset:] += (
                    wet[:-offset] * side * 0.62 ** repeat
                )

        # Mai più forte di quanto un disco possa reggere.
        loud = np.abs(result) > 0.7
        result[loud] = np.sign(result[loud]) * (
            0.7 + 0.25 * np.tanh((np.abs(result[loud]) - 0.7) / 0.25)
        )
        return result

    # ---- spettacoli ----

    def voices(self):
        """Frasi da campionare: del nuovo brano e di quello che esce."""
        plan = self.plan
        fresh = self.phrase(
            self.b, plan["entry_time"], self.shift
        ) or self.phrase(self.b, self.b.length / self.rate * .3, self.shift)
        begin = plan["start_time"] - 16 * self.beat
        return fresh, self.phrase(self.a, begin, 1.0)

    def ending(self, drop, roll=True, vocal=None, silence=1.0):
        """Ciò che precede ogni drop: salita, rullata, vuoto, botta."""
        long = min(16, drop / 2)
        self.riser(drop - silence / 2, long)

        if roll:
            sound = self.from_a(drop - 8, 1, ("drums", "other"))
            self.roll(drop - silence, sound, 0.5, min(8, int(drop / 3)))
        self.snares(drop - silence / 2, min(8, int(drop / 3)))
        self.suck(drop, self.b, self.drop_moment(drop))
        if vocal and silence >= 1:
            # Nel vuoto si sente solo la voce: "e ora..."
            size = int(silence * self.beat * self.rate)
            self.put(drop - silence, _edges(
                vocal[0][:size], self.rate
            ), 0.75, 0.3)
        self.impact(drop)

    def drop_moment(self, drop):
        """Secondi del nuovo brano che suoneranno sul drop."""
        plan = self.plan
        if plan["style"] in INCOMING_AT:
            return plan["entry_time"]
        return plan["entry_time"] + drop * 60.0 / plan["bpm_b"]

    def show(self):
        plan, style = self.plan, self.plan["style"]
        total = 4 * plan["bars"]
        drop = drop_point(style) * total
        third = drop / 3
        fresh, old = self.voices()

        if style == "mash_build":
            self.chops(third - 8, third, fresh, 0.75)
            self.suck(third, self.b, self.drop_moment(third), 2, .5)
            self.impact(third, 0.45)
            self.ending(drop, vocal=fresh)
            if old and plan.get("key_ok"):
                self.chops(drop + 6, drop + 8, old, .7, .6, 1)

        elif style == "drum_battle":
            for index in range(int(2 * third), int(drop - 4), 2):
                source, moment = (self.b, self.drop_moment(index)) if (
                    index // 2 % 2
                ) else (None, 0)
                hit = (
                    source.read(moment, self.beat, ("drums",)) if source
                    else self.from_a(index, 1, ("drums",))
                )
                half = int(.5 * self.beat * self.rate)
                for step in range(2):
                    self.put(index + 1 + step / 2, _edges(
                        hit[:half], self.rate
                    ), 0.9)
            self.chops(2 * third, drop - 4, fresh, 0.6, .2, 2)
            self.roll(
                drop - 1, self.from_a(drop - 4, 1, ("drums",)), .75, 4, 3.0
            )
            self.ending(drop, roll=False, vocal=fresh)

        elif style == "fake_drop":
            fake = drop - 8
            self.chops(0, third - 1, fresh, 0.55)
            self.riser(fake, min(16, fake))
            self.snares(fake, 8, .4)
            self.roll(
                fake, self.from_a(fake - 8, 1, ("drums", "other")), .7
            )
            self.impact(fake, .8)
            clap = self.snare()
            if clap is not None:
                for beat in (1, 3, 5):
                    self.put(fake + beat, clap, .45, .35)
            if not plan.get("voice_alone"):
                self.chops(fake, drop - 1, fresh, 1.0, .4)
            self.riser(drop - .25, 4, .9)
            self.suck(drop, self.b, self.drop_moment(drop))
            self.impact(drop, 1.1)

        elif style == "vocal_loop":
            pieces = self.phrase(
                self.a, plan["start_time"] - 16 * self.beat, self.shift
            ) or fresh
            step = 8
            place = third
            while place < drop - 8:
                self.chops(
                    place, min(place + step, drop - 8), pieces,
                    0.95, 0.3
                )
                place += step
            if pieces:
                self.roll(drop - 1, pieces[0], .7, 8, 7.0)
            self.ending(drop, roll=False, vocal=pieces)

        elif style == "vocal_tease":
            self.chops(2, drop - 8, fresh, 0.95, 0.3)
            if fresh:
                self.roll(drop - 1, fresh[0], .65, 8, 5.0)
            self.ending(drop, vocal=fresh)

        elif style == "chop_drop":
            self.chops(4, drop - 8, fresh or old, 1.0, .3)
            if fresh or old:
                self.roll(drop - 1, (fresh or old)[0], .65, 8, 7.0)
            self.ending(drop, vocal=fresh)

        elif style == "tempo_morph":
            self.morph(8, drop, fresh)
            self.riser(drop - .25, 16)
            self.suck(drop, self.b, self.drop_moment(drop))
            self.impact(drop)

        elif style == "rewind":
            self.chops(max(0, drop - 16), drop - 6, old or fresh, .7, .3)
            self.rewind(drop - 1, 4)
            if fresh:
                self.put(drop - 1, _edges(
                    fresh[0][:int(self.beat * self.rate)], self.rate
                ), 1.1, .4)
            self.suck(drop, self.b, self.drop_moment(drop), 2, .6)
            self.impact(drop, 1.1)

    def morph(self, first, drop, fresh):
        """
        Una batteria sola che dal tempo di un brano arriva a quello
        dell'altro: quando il nuovo parte, l'orecchio è già lì.
        """
        slow = self.beat
        fast = 60.0 / self.plan["bpm_b"]
        while fast > 1.42 * slow:
            fast /= 2
        while fast < 0.71 * slow:
            fast *= 2
        span = (drop - first) * slow
        count = int(round(span / ((slow + fast) / 2)))
        x = np.linspace(0, 1, count)
        low, high = 0.05, 20.0

        # Curva con cui i colpi riempiono esattamente lo spazio.
        def steps(power):
            return slow * (fast / slow) ** (x ** power)

        for _ in range(40):
            middle = math.sqrt(low * high)
            longer = steps(middle).sum() > span
            if longer == (fast < slow):
                high = middle
            else:
                low = middle
        times = first * slow + np.concatenate((
            [0.0], np.cumsum(steps(math.sqrt(low * high)))
        ))
        kick = self.from_a(first, 1, ("drums",))
        clap = self.snare()
        new = self.b.read(self.plan["entry_time"], fast, ("drums",))

        for index in range(count):
            share = index / count
            size = int((times[index + 1] - times[index]) * self.rate)
            left = count - index
            source = new if share > .6 and _rms(new) > .02 else kick
            cuts = 1 if left > 8 else 2 if left > 4 else 4
            for cut in range(cuts):
                self.put_at(
                    times[index] + cut * size / cuts / self.rate,
                    _edges(source[:size // cuts], self.rate),
                    .9 if cut == 0 else .6
                )
            if clap is not None and index % 2 and left > 2:
                self.put_at(times[index], clap, .5)
            if fresh and left > 4 and index % 4 in (0, 3):
                self.put_at(times[index], _edges(
                    fresh[0][:size], self.rate
                ), .8, .3)
        if fresh:
            for index in (4, 3, 2):
                self.put_at(times[-1 - index], _edges(
                    fresh[0][:int(fast * self.rate)], self.rate
                ), .9, .2)

    def garnish(self, drop):
        """Le transizioni classiche: un risucchio, una botta, una voce."""
        style = self.plan["style"]
        soft = self.plan.get("smooth") == 2
        calm = .6 if soft or style in ("reverb_out", "echo_out") else 1.0
        self.suck(drop, self.b, self.drop_moment(drop), 4, .75 * calm)

        if style not in ("spinback", "scratch"):
            self.riser(drop - .1, min(8, drop), .5 * calm)
        if style not in ("reverb_out",):
            self.impact(drop, .7 * calm)

        fresh = None if style in (
            "call_response", "acapella_out", "stem_swap"
        ) else self.voices()[0]

        if fresh and drop >= 8:
            self.chops(
                drop - 8, drop - (2 if style in INCOMING_AT else 4), fresh,
                .65 * calm
            )


def build_layer(plan, a, b, out_rate):
    """
    La traccia in più per una transizione, o None se non serve. "out_rate"
    è la velocità del brano che esce.
    """
    style = plan["style"]
    tempo = plan["bpm_a"] * out_rate
    clock = None
    seconds = plan["bars"] * 240.0 / tempo

    if style == "tempo_ride":
        ride = TempoRide(plan["bars"], tempo, plan["bpm_b"])
        seconds = ride.duration
        half = ride.beats / 2

        clock = lambda beat: (  # noqa: E731
            ride.ramp + (beat - half) * 60.0 / ride.meeting
        )
        tempo = ride.meeting

    composer = Composer(a, b, plan, tempo, seconds, clock)

    if style in SHOWS:
        composer.show()
    elif style == "tempo_ride":
        drop = half + half * SWAP_AT.get(plan["blend"], .5)
        beats = drop - half
        composer.suck(
            drop, b,
            plan["entry_time"] + beats * 60.0 / plan["bpm_b"], 4, .6
        )
        composer.riser(drop - .1, min(8, beats), .4)
        composer.impact(drop, .5)
        fresh = composer.voices()[0] if plan["blend"] != "stem_swap" else None
        composer.chops(half + max(0, beats - 8), drop - 4, fresh, .55)
    else:
        form = plan["blend"] if style == "key_ride" else style
        if form == "call_response":
            place = .5
        else:
            place = drop_point(form)
        composer.garnish(place * 4 * plan["bars"])

    return composer.finish()


# ======================================================
# TOCCHI MENTRE UN BRANO SUONA DA SOLO
# ======================================================

TOUCHES = {
    "drum_gap": "stacco di batteria",
    "roll": "rullata",
    "voice_echo": "eco sulla voce",
    "sweep": "filtro che si riapre",
    "acapella": "solo voce",
    "stutter": "voce balbettata",
    "juggle": "batteria rimontata"
}


def build_touch(kind, source, moment):
    """
    Un tocco che finisce sulla prima battuta di una frase ("moment", in
    secondi). Restituisce (inizio in campioni, differenza da sommare al
    brano), oppure None se lì non funzionerebbe.
    """
    rate, trim = source.rate, source.trim
    down = round(source.map.beat(moment))

    def at(beat):
        return int(round(source.map.time(down + beat) * rate))

    first, end = at(-8), at(4)
    zero = at(0)

    if first < 0 or end > source.length:
        return None

    if source.stems:
        parts = {n: source.stems[n][first:end] for n in STEMS}
    elif kind in ("drum_gap", "roll", "sweep"):
        # Senza stem: bassi e colpi si separano con un filtro.
        audio = source.audio[first:end]
        high = _pass(audio, 400, "highpass", source.rate)
        parts = dict.fromkeys(STEMS, np.zeros_like(audio))
        parts.update(drums=audio - high, other=high)
    else:
        return None
    whole = sum(parts.values())
    result = np.array(whole)
    z = zero - first
    beat = (at(0) - at(-4)) // 4

    def part(names, start, length):
        return sum(parts[n][start:start + length] for n in names)

    def gate(start, stop):
        """1 fuori dal tratto, 0 dentro, con bordi di 4 millisecondi."""
        mask = np.ones(len(whole), dtype=np.float32)
        fade = int(.004 * rate)
        mask[start:stop] = 0
        mask[start - fade:start] = np.linspace(1, 0, fade)
        mask[stop - fade:stop] = np.linspace(0, 1, fade)
        return mask[:, None]

    voice = _rms(parts["vocals"][z - 4 * beat:z]) * trim
    drums = _rms(parts["drums"]) * trim

    if kind == "drum_gap":
        if drums < .03:
            return None
        mask = gate(z - 2 * beat, z)
        result = (
            (parts["drums"] + parts["bass"]) * mask
            + parts["vocals"] + parts["other"]
        )

    elif kind == "roll":
        mask = gate(z - 2 * beat, z)
        result = whole * mask
        sound = part(STEMS, z - 2 * beat, beat)
        place = z - 2 * beat
        for step in (.5, .5, .25, .25, .125, .125, .125, .125):
            size = int(step * beat)
            chunk = _edges(sound[:size], rate)
            result[place:place + size] += chunk * .95
            place += size

    elif kind == "voice_echo":
        if voice < .03:
            return None
        throw = _pass(
            parts["vocals"][z - 2 * beat:z], 350, "highpass", rate
        )
        throw = _edges(throw, rate, .02, .02)
        mask = gate(z - beat, z)
        result = parts["vocals"] + parts["other"] + (
            parts["drums"] + parts["bass"]
        ) * mask
        for repeat in range(1, 6):
            start = z - 2 * beat + int(repeat * .75 * beat)
            stop = min(len(result), start + len(throw))
            result[start:stop] += throw[:stop - start] * .6 * .6 ** repeat

    elif kind == "sweep":
        thin = _pass(_pass(
            whole, 900, "highpass", rate
        ), 300, "highpass", rate)
        wet = np.zeros(len(whole), dtype=np.float32)
        # Le battute non sono tutte uguali al campione.
        length = min(z, 8 * beat)
        wet[z - length:z] = np.linspace(0, 1, length) ** 1.4
        fade = int(.004 * rate)
        wet[z - fade:z] *= np.linspace(1, 0, fade)
        result = whole * (1 - wet[:, None]) + thin * wet[:, None]

    elif kind == "acapella":
        if voice < .045:
            return None
        mask = gate(z - 4 * beat, z)
        result = parts["vocals"] + (whole - parts["vocals"]) * mask
        # Un colpo sul 2 e sul 4 tiene il tempo.
        for back in (3, 1):
            hit = _edges(part(("drums",), z - back * beat, beat // 2), rate)
            result[z - back * beat:z - back * beat + len(hit)] += hit

    elif kind == "stutter":
        sound = parts["vocals"][z:z + beat]
        if _rms(sound[:beat // 2]) * trim < .035:
            return None
        mask = gate(z - 2 * beat, z)
        result = parts["other"] + parts["drums"] + (
            parts["vocals"] + parts["bass"]
        ) * mask
        for place, size in (
            (2, .5), (1.5, .5), (1, .25), (.75, .25), (.5, .25), (.25, .25)
        ):
            start = z - int(place * beat)
            chunk = _edges(sound[:int(size * beat)], rate)
            result[start:start + len(chunk)] += chunk * .95

    elif kind == "juggle":
        if drums < .04:
            return None
        mask = gate(z - 4 * beat, z)
        result = whole - parts["drums"] * (1 - mask)
        half = beat // 2
        for index, piece in enumerate((0, 1, 0, 0, 2, 3, 6, 7)):
            start = z - 4 * beat + index * half
            chunk = _edges(part(
                ("drums",), z - 4 * beat + piece * half, half
            ), rate, .001, .004)
            result[start:start + len(chunk)] += chunk

    difference = result - whole
    # Prima e dopo il tocco il brano è identico.
    fade = int(.02 * rate)
    difference[:fade] *= np.linspace(0, 1, fade)[:, None]
    difference[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return first, difference.astype(np.float32)
