"""
Il "cervello" del DJ: sceglie il brano successivo e progetta la
transizione (dove uscire, dove entrare, con quale tecnica).
"""

import hashlib
import math
import random
import re

from beat_tracker import BeatMap
from harmony import agreement
from transitions import (
    BLENDS, DEFAULT_STYLES, EXTRAS, FREE_SHOWS, INCOMING_AT, SHOWS, SMOOTH,
    STEM_ONLY, STYLES, SWAP_AT, SYNC_SHOWS, WHOLE_SHOWS,
    TempoRide, drop_point
)


NOTES = {
    "c": 0, "c#": 1, "db": 1, "d": 2, "d#": 3, "eb": 3, "e": 4, "f": 5,
    "f#": 6, "gb": 6, "g": 7, "g#": 8, "ab": 8, "a": 9, "a#": 10,
    "bb": 10, "b": 11
}

# Massima correzione di velocità accettabile in un beatmatch.
MAX_STRETCH = 0.08
# Nel remix continuo si privilegia l'intreccio dei brani.
REMIX_STRETCH = 0.10
# Cambio graduale: distanza massima fra i tempi. I due brani si vengono
# incontro, quindi ciascuno si sposta al più del 14%.
MAX_RIDE = 1.30
# Cambio di tonalità: oltre 2 semitoni la voce suona finta.
MAX_PITCH = 2
# Sotto questa correzione di velocità l'intonazione non cambia in modo
# avvertibile (un terzo di semitono).
PITCH_SAFE = 0.02

STYLE_BARS = {
    "stem_swap": 16, "bass_swap": 16, "filter": 8,
    "echo_out": 4, "drop": 5, "brake": 2, "crossfade": 8,
    "drum_swap": 16, "double_drop": 16, "call_response": 8,
    "dual_filter": 8, "acapella_out": 8, "cut": 2,
    "reverb_out": 4, "spinback": 2, "gate": 4, "riser": 8,
    "tempo_ride": 32, "scratch": 4,
    "mash_build": 16, "drum_battle": 16, "fake_drop": 16,
    "vocal_loop": 16, "vocal_tease": 16,
    "chop_drop": 8, "tempo_morph": 8, "rewind": 8,
    "voice_first": 16, "genre_bridge": 8, "suspend": 8
}

# Durata con carattere morbido, se diversa.
SMOOTH_BARS = {
    "bass_swap": 32, "echo_out": 8, "reverb_out": 8, "crossfade": 16
}
# Gesti istantanei: allungarli non avrebbe senso.
FIXED_BARS = ("cut", "spinback", "brake", "scratch")
# Transizioni che si sentono come uno stacco: quanto il carattere morbido
# le sfavorisce (e quello energico le favorisce, in parte).
SHARP = {
    "cut": 0.7, "spinback": 0.6, "brake": 0.6, "gate": 0.5, "drop": 0.5,
    "call_response": 0.4, "double_drop": 0.3, "riser": 0.3,
    "acapella_out": 0.25, "scratch": 0.55
}
# Sovrapposizioni possibili dopo un cambio graduale di tempo.
RIDE_BLENDS = (
    "stem_swap", "bass_swap", "filter", "drum_swap", "dual_filter"
)
# Scelte dell'utente su come mixare. "length" moltiplica la durata.
DEFAULT_OPTIONS = {
    "smooth": SMOOTH, "length": 1.0, "bars": None,
    "extras": (), "order": None, "blend": None, "styles": None,
    # Fantasia: 0 transizioni pulite, 1 creative, 2 da spettacolo.
    "creative": 2
}
# Quanto piacciono all'Auto DJ i passaggi in più fasi.
SHOW_VALUES = {
    "mash_build": 1.6, "vocal_tease": 1.5, "vocal_loop": 1.5,
    "fake_drop": 1.5, "drum_battle": 1.5, "voice_first": 1.6,
    "chop_drop": 1.6, "tempo_morph": 1.6, "rewind": 1.4,
    "genre_bridge": 1.6, "suspend": 1.5
}

# Quanto pesa, nella scelta, aver usato da poco la stessa tecnica
# (dalla transizione più recente alla più lontana).
REPEAT_COST = (1.2, 0.95, 0.75, 0.6, 0.5, 0.4, 0.3, 0.25, 0.2, 0.15)
# Tecniche che all'orecchio si somigliano: dopo una, le altre del gruppo
# aspettano un po'.
FAMILIES = {
    "voce": ("vocal_loop", "vocal_tease", "chop_drop", "mash_build",
             "voice_first"),
    "tensione": ("drop", "riser", "gate", "fake_drop"),
    "batteria": ("drum_battle", "tempo_morph", "drum_swap", "genre_bridge"),
    "intreccio": ("stem_swap", "bass_swap", "filter", "dual_filter",
                  "key_ride", "tempo_ride", "crossfade", "double_drop"),
    "disco": ("scratch", "spinback", "rewind", "brake", "cut"),
    "spazio": ("echo_out", "reverb_out", "acapella_out", "suspend")
}
FAMILY_OF = {
    style: name for name, styles in FAMILIES.items() for style in styles
}
FAMILY_COST = (0.35, 0.2, 0.1)
# Quanto conta non uscire mentre il cantante tiene una parola: vale uno
# spostamento di qualche frase, non di mezzo brano.
HELD_COST = 0.9

# Serata che cresce: di quanto l'energia cercata si scosta da quella
# richiesta, all'inizio e al culmine.
RISE = (-0.2, 0.3)
# Con tanti brani la serata va a ondate: si sale, si prende fiato, si risale.
WAVE = 16
# Con pochi brani: quale scegliere fra quelli rimasti, dal più calmo (0).
SHORT_RISE = 0.2

# Quanto l'estro della serata può spostare la scelta.
WHIM = 0.22

# Generi che condividono il modo di stare a tempo.
GROOVE_OF = {
    "House": "club", "Techno": "club", "Dance": "club", "Disco": "club",
    "Hard": "club", "Rap": "urban", "R&B": "urban", "Latino": "latin",
    "Pop": "band", "Rock": "band"
}
# Fra ritmi diversi due basi intere insieme fanno confusione: meglio
# scambiarsi una parte sola, o costruire un ponte.
CROSS_GENRE = {
    "genre_bridge": 0.2, "voice_first": 0.25, "suspend": 0.25,
    "drum_swap": 0.25, "acapella_out": 0.2, "mash_build": 0.15,
    "tempo_morph": 0.1, "chop_drop": 0.1,
    "bass_swap": -0.3, "filter": -0.2, "dual_filter": -0.15,
    "double_drop": -0.15, "stem_swap": -0.05
}

# Finali possibili per i passaggi in più fasi e quanto piacciono.
ENDING_VALUES = {
    "roll": 0.6, "voice": 0.55, "fill": 0.55, "echo": 0.5, "stop": 0.45,
    "clean": 0.4
}

REASONS = {
    "stem_swap": "Tempo e tonalità compatibili: la voce uscente canta sulla "
                 "nuova base prima del cambio.",
    "bass_swap": "Tempo e tonalità compatibili: blend lungo con scambio dei "
                 "bassi.",
    "filter": "Tonalità lontane: il filtro svuota il brano uscente mentre "
              "entra il nuovo.",
    "dual_filter": "Un brano si chiude mentre l'altro si apre: le armonie "
                   "si toccano poco.",
    "drum_swap": "Tonalità lontane: la nuova batteria accompagna il brano "
                 "uscente, poi cambia tutto insieme.",
    "double_drop": "Stesso tempo e tonalità compatibili: le due parti forti "
                   "arrivano insieme.",
    "call_response": "Tempi agganciati ed energia alta: i brani si alternano "
                     "prima del cambio.",
    "acapella_out": "Qui il brano canta: lascio la voce da sola e poi entra "
                    "il nuovo.",
    "echo_out": "Tempi troppo diversi per sovrapporre i brani: lascio "
                "sfumare questo e faccio partire il nuovo sulla frase.",
    "drop": "Serve un colpo di scena: loop sempre più corto e poi il nuovo "
            "brano.",
    "cut": "Tempi troppo diversi per sovrapporre i brani: taglio secco "
           "sulla battuta.",
    "brake": "Il vinile frena e parte il nuovo brano.",
    "crossfade": "Una dissolvenza semplice da un brano all'altro.",
    "reverb_out": "Il riverbero copre il passaggio: il nuovo brano emerge "
                  "da sotto.",
    "spinback": "Il vinile torna indietro e il nuovo brano riparte da zero.",
    "gate": "Il suono si spezza a tempo e prepara il cambio.",
    "tempo_ride": "Porto poco a poco i due brani allo stesso tempo, poi "
                  "suonano insieme.",
    "riser": "La tensione sale e il nuovo brano entra con la sua parte "
             "forte.",
    "key_ride": "Le tonalità sono lontane: intono il nuovo brano a questo, "
                "così possono suonare insieme.",
    "mash_build": "La voce di questo brano canta sulla base del prossimo, "
                  "poi tensione, un attimo di vuoto e drop.",
    "drum_battle": "Le due batterie si sfidano sotto la voce, sempre più in "
                   "fretta, fino al drop.",
    "fake_drop": "Faccio salire la tensione, ma al posto del drop lascio la "
                 "voce nuova da sola. Il drop vero arriva dopo.",
    "vocal_loop": "Prendo una frase di questo brano e la stringo in loop "
                  "mentre sotto cresce il prossimo.",
    "vocal_tease": "Rimonto a tempo la voce del prossimo brano per "
                   "annunciarlo, poi drop.",
    "chop_drop": "I tempi sono diversi: suono a pezzetti la voce del "
                 "prossimo su questo, poi rullata e drop.",
    "tempo_morph": "I tempi sono diversi: lascio sola la batteria e la porto "
                   "al tempo del prossimo.",
    "rewind": "Rewind: il disco torna indietro, un attimo di vuoto e "
              "riparte con il prossimo.",
    "voice_first": "Il nuovo cantante entra su questa base, poi sotto gli "
                   "arriva la sua.",
    "genre_bridge": "Costruisco una batteria con i suoni dei due brani e la "
                    "porto da un ritmo all'altro.",
    "suspend": "Fermo il ritmo e lascio le note nell'aria: da lì può "
               "ripartire qualsiasi brano.",
    "scratch": "Graffio il nuovo brano a tempo su questo, poi lo lascio "
               "partire."
}


def groove_of(track):
    """Famiglia ritmica del genere, o None se non si conosce."""
    return GROOVE_OF.get((track or {}).get("genre") or "")


def analysis_of(track):
    return (track or {}).get("analysis") or {}


def camelot(key):
    """Posizione sulla ruota di Camelot: (1..12, 'A' minore / 'B' maggiore)."""
    parts = str(key or "").lower().split()

    if not parts or parts[0] not in NOTES:
        return None

    pitch = NOTES[parts[0]]
    minor = len(parts) > 1 and parts[1].startswith("min")

    if minor:
        pitch = (pitch + 3) % 12   # relativa maggiore

    return (pitch * 7 + 7) % 12 + 1, "A" if minor else "B"


def key_score(key_a, key_b):
    a, b = camelot(key_a), camelot(key_b)

    if a is None or b is None:
        return 0.5

    steps = min((a[0] - b[0]) % 12, (b[0] - a[0]) % 12)

    if steps == 0:
        return 1.0 if a[1] == b[1] else 0.9
    if steps == 1:
        return 0.85 if a[1] == b[1] else 0.6

    return 0.35 if steps == 2 else 0.1


def key_shift(key_from, key_to):
    """Semitoni (-3..+3) che rendono compatibili due tonalità."""
    source = camelot(key_from)

    if source is None or camelot(key_to) is None:
        return 0

    names = list(NOTES)
    note, *mode = str(key_from).lower().split()

    def score(shift):
        pitch = (NOTES[note] + shift) % 12
        name = next(n for n in names if NOTES[n] == pitch)
        value = key_score(" ".join([name] + mode), key_to)
        return value - 0.04 * abs(shift)

    return max(range(-3, 4), key=score)


def _notes(track):
    return analysis_of(track).get("notes")


def harmony_of(current, following, shift=0):
    """
    Quanto le armonie di due brani stanno bene insieme (0..1, bene da 0.8),
    alzando il secondo di "shift" semitoni.
    """
    a, b = _notes(current), _notes(following)

    if not a or not b:
        # Analisi della versione precedente: solo il nome della tonalità.
        return key_score(
            analysis_of(current).get("key"), analysis_of(following).get("key")
        )

    # Da 0.45 in su le note coincidono anche nel punto del mix.
    return max(0.0, min(1.0, agreement(a, b, shift) * 0.8 / 0.45))


def tune_shift(current, following):
    """
    Semitoni (-2..+2) da dare al secondo brano perché possa suonare insieme
    al primo; 0 se non serve o se non basta.
    """
    if not _notes(current) or not _notes(following):
        return small_shift(
            analysis_of(following).get("key"), analysis_of(current).get("key")
        )

    if harmony_of(current, following) >= 0.8:
        return 0

    def score(shift):
        # Meno si sposta, più la voce resta naturale.
        return agreement(
            _notes(current), _notes(following), shift
        ) - 0.04 * abs(shift)

    best = max(
        (s for s in range(-MAX_PITCH, MAX_PITCH + 1) if s), key=score
    )
    return best if harmony_of(current, following, best) >= 0.8 else 0


def vocal_shift(vocal, base):
    """Semitoni (-3..+3) per portare una voce sulla base di un altro."""
    if not _notes(vocal) or not _notes(base):
        return key_shift(
            analysis_of(vocal).get("key"), analysis_of(base).get("key")
        )

    return max(range(-3, 4), key=lambda shift: agreement(
        _notes(base), _notes(vocal), shift
    ) - 0.04 * abs(shift))


def small_shift(key_from, key_to):
    """Come tune_shift, dai soli nomi delle tonalità."""
    if (
        camelot(key_from) is None or camelot(key_to) is None
        or key_score(key_from, key_to) >= 0.8
    ):
        return 0

    note, *mode = str(key_from).lower().split()
    names = {pitch: name for name, pitch in NOTES.items()}

    def score(shift):
        name = names[(NOTES[note] + shift) % 12]
        return key_score(" ".join([name] + mode), key_to)

    good = [
        shift for shift in range(-MAX_PITCH, MAX_PITCH + 1)
        if shift and score(shift) >= 0.8
    ]
    # Meno si sposta, più la voce resta naturale.
    return min(good, key=lambda s: (abs(s), -score(s))) if good else 0


def match_tempo(bpm_a, bpm_b):
    """
    BPM di B letto come normale, doppio o dimezzato, scegliendo quello più
    vicino ad A. Restituisce (bpm effettivo, scarto relativo).
    """
    if bpm_a <= 0 or bpm_b <= 0:
        return bpm_b, 9.0

    best = min(
        (bpm_b, bpm_b * 2, bpm_b / 2),
        key=lambda value: abs(math.log(value / bpm_a))
    )
    return best, abs(bpm_a / best - 1.0)


class Grid:
    """Griglia musicale di un brano: battute, frasi, energia e voce."""

    def __init__(self, track):
        analysis = analysis_of(track)
        grid = analysis.get("grid")
        bars = analysis.get("bars") or {}

        self.duration = float(
            analysis.get("duration") or (track or {}).get("duration") or 0
        )

        if grid:
            self.bpm = float(grid["bpm"])
            self.first = float(grid["first_downbeat"])
            self.phrase = int(grid["phrase_bar"])
            self.stable = bool(grid["stable"])
        else:
            # Analisi della vecchia versione: tempo ricavato dai beat.
            beats = analysis.get("beats") or []
            self.bpm = float(analysis.get("bpm") or 0)

            if len(beats) > 32:
                self.bpm = 60.0 * (len(beats) - 1) / (beats[-1] - beats[0])

            self.first = float(beats[0]) if beats else 0.0
            self.phrase = 0
            self.stable = False

        self.bpm = self.bpm if self.bpm > 0 else 120.0
        self.bar = 240.0 / self.bpm
        # Beat uno per uno, se il brano accelera e rallenta.
        self.beats = (grid or {}).get("beats")
        self.variable = bool(self.beats)
        self.map = BeatMap(self.bpm, self.first, self.beats)
        self.count = max(
            1, int(self.position(self.duration))
        )
        self.trust = self._fill(bars.get("trust"), 1.0)
        self.energy = self._fill(bars.get("energy"), 0.8)
        self.vocals = self._fill(bars.get("vocals"), 0.5)

        if not analysis.get("vocals_known"):
            self.vocals = [0.5] * self.count

        # Ultima battuta con musica vera, prima della coda.
        loud = [i for i, v in enumerate(self.energy) if v > 0.3]
        self.last = loud[-1] + 1 if loud else self.count

    def _fill(self, values, default):
        values = [float(v) for v in values or []][:self.count]
        return values + [default] * (self.count - len(values))

    def time(self, bar):
        if self.variable:
            return self.map.time(4.0 * bar)
        return self.first + bar * self.bar

    def position(self, seconds):
        if self.variable:
            return self.map.beat(seconds) / 4.0
        return (seconds - self.first) / self.bar

    def tempo(self, bar, bars):
        """BPM medio in quel tratto (sempre lo stesso se è regolare)."""
        if not self.variable:
            return self.bpm
        return bars * 240.0 / (self.time(bar + bars) - self.time(bar))

    def reliable(self, bar, bars):
        """Quanto è chiaro il ritmo in quel tratto (0..1)."""
        return self.mean(self.trust, bar, bars) if self.variable else 1.0

    def mean(self, values, start, length):
        part = values[max(0, int(start)):max(0, int(start + length))]
        return sum(part) / len(part) if part else 0.0

    def as_dict(self):
        grid = {"bpm": self.bpm, "first_downbeat": self.first}

        if self.variable:
            grid["beats"] = self.beats
        return grid


class SmartDJ:

    TRANSITIONS = STYLES

    def __init__(self):
        self.energy_target = 0.55
        self.target_bpm = None
        # Tutti i brani suonati da quando l'app è aperta, in ordine.
        self.last_tracks = []

        # Coda richiesta dall'utente (id dei brani).
        self.queue = []
        # Scaletta preparata: gli id dei brani, in ordine.
        self.setlist = []
        # Voti e gusti dell'utente (DJMemory), se ci sono.
        self.memory = None
        self._links = {}
        # Stile richiesto: per la prossima transizione o per tutte.
        self.next_style = None
        self.preferred_style = None
        # Stili che l'Auto DJ può scegliere da solo.
        self.allowed_styles = set(DEFAULT_STYLES)
        # Come mixare: sempre, e solo per la prossima transizione.
        self.options = dict(DEFAULT_OPTIONS)
        self.next_options = {}
        # Quanto del brano suonare prima di mixare.
        self.exit_target = 0.72

        # La serata cresce, oppure resta all'energia richiesta.
        self.rising = True
        # Brani suonati in questa serata.
        self.step = 0
        # Quanto si canta, ogni 50 ms, nei brani caricati con gli stem.
        self.voices = {}

        self.energy_rank = {}
        self.recent_styles = []
        self.recent_endings = []
        # Ogni serata ha il suo estro: gli stessi brani, un'altra volta,
        # si mixano in un altro modo.
        self.mood = random.getrandbits(32)
        self.last_transition_plan = None

    # --------------------------------------------------
    # PREFERENZE
    # --------------------------------------------------

    def set_energy(self, value):
        self.energy_target = max(0.0, min(1.0, float(value)))

    def set_target_bpm(self, bpm):
        self.target_bpm = (
            None if bpm is None else max(60.0, min(200.0, float(bpm)))
        )

    def set_library(self, tracks):
        """
        Energia relativa alla libreria: 0 il brano più calmo, 1 il più
        carico. Conta il volume medio e, in parte, il tempo.
        """
        values = {}
        self._links = {}

        for track in tracks:
            analysis = analysis_of(track)

            if analysis:
                level = float(
                    (analysis.get("energy") or {}).get("average") or 0
                )
                bpm = float(analysis.get("bpm") or 0)
                values[track["id"]] = level * (0.6 + 0.4 * bpm / 128.0)

        order = sorted(values, key=values.get)
        self.energy_rank = {
            track_id: index / max(1, len(order) - 1)
            for index, track_id in enumerate(order)
        }

    def energy_goal(self, tracks):
        """Energia del prossimo brano, fra quelli che restano da suonare."""
        if not self.rising or not tracks:
            return self.energy_target

        levels = sorted(self.energy_of(t) for t in tracks)

        def among(share):
            return levels[int(
                max(0.05, min(0.95, share)) * (len(levels) - 1)
            )]

        if self.step + len(tracks) <= 2 * WAVE or len(tracks) <= WAVE:
            # Pochi brani: suonando ogni volta uno dei più calmi rimasti si
            # sale da soli, e i più forti restano per il finale.
            return among(SHORT_RISE + self.energy_target - 0.55)

        wave, place = divmod(self.step, WAVE)
        place /= WAVE
        low, high = RISE
        # Dopo la prima ondata si riparte da più in alto.
        low = low if not wave else 0.0
        climb = 0.5 - 0.5 * math.cos(math.pi * min(1.0, place / 0.75))
        return among(self.energy_target + low + (high - low) * climb)

    def energy_of(self, track):
        return self.energy_rank.get((track or {}).get("id"), 0.5)

    # --------------------------------------------------
    # SCELTA DEL BRANO
    # --------------------------------------------------

    def score_track(self, current, candidate, goal=None):
        analysis = analysis_of(candidate)

        if not analysis:
            return 0.0

        bpm = float(analysis.get("bpm") or 0)
        level = self.energy_of(candidate)
        score = 0.30 * (1.0 - abs(
            level - (self.energy_target if goal is None else goal)
        ))

        if goal is not None and current is not None:
            # Si sale un gradino alla volta, senza sbalzi.
            score -= 0.30 * abs(level - self.energy_of(current))

        if self.target_bpm:
            _, distance = match_tempo(self.target_bpm, bpm)
            score += 0.25 * max(0.0, 1.0 - distance / 0.15)

        if current is None:
            return score + 0.1

        here = analysis_of(current)
        _, distance = match_tempo(float(here.get("bpm") or 0), bpm)

        if distance <= 0.03:
            tempo = 1.0
        elif distance <= MAX_STRETCH:
            tempo = 0.8
        else:
            # Non si possono sovrapporre: solo se non c'è di meglio.
            tempo = max(0.0, 0.2 - distance)

            if distance <= MAX_RIDE - 1.0 and (
                Grid(current).stable and Grid(candidate).stable
            ):
                # Ci si arriva con un cambio graduale di tempo.
                tempo = 0.45

        if Grid(current).variable or Grid(candidate).variable:
            # Conta il tempo nel punto in cui si incontrano, non la media.
            if not self.link(current, candidate)[0]:
                tempo = min(tempo, 0.1)

        score += tempo * 0.40
        harmony = harmony_of(current, candidate)

        if tempo >= 0.45 and "key_ride" in self.allowed_styles and (
            tune_shift(current, candidate)
        ):
            harmony = max(harmony, 0.5)

        score += harmony * 0.30

        artist = str(candidate.get("artist", "")).lower()

        if artist and artist != "sconosciuto" and (
            artist == str(current.get("artist", "")).lower()
        ):
            score -= 0.08

        if self.memory:
            score += self.memory.pair_bias(current["id"], candidate["id"])

        return score

    def link(self, current, following):
        """
        Come si legano due brani: ("sync", valore) se si sovrappongono
        subito, ("ride", valore) con un cambio graduale di tempo, (None,
        valore) se serve uno stacco. Più è alto il valore, meglio è.
        """
        allowed = self.allowed_styles or DEFAULT_STYLES
        key = (
            current["id"], following["id"],
            "tempo_ride" in allowed, "key_ride" in allowed
        )

        if key not in self._links:
            a, b = Grid(current), Grid(following)
            bpm_a = a.tempo(max(0.0, min(
                a.count - 16.0, a.position(self.exit_target * a.duration)
            )), 16)
            bpm_b, _ = match_tempo(bpm_a, b.tempo(4, 32))
            steady = a.stable and b.stable
            harmony = harmony_of(current, following)

            if key[3] and harmony < 0.8 and tune_shift(current, following):
                harmony = 0.8

            if steady and abs(bpm_a / bpm_b - 1.0) <= MAX_STRETCH and any(
                style in BLENDS for style in allowed
            ):
                self._links[key] = ("sync", 1.0 + 0.3 * harmony)
            elif steady and key[2] and (
                abs(math.log(bpm_a / bpm_b)) <= math.log(MAX_RIDE)
            ):
                self._links[key] = ("ride", 0.7 + 0.2 * harmony)
            else:
                self._links[key] = (None, 0.0)

        kind, value = self._links[key]
        return kind, value + (self.memory.pair_bias(
            current["id"], following["id"]
        ) if self.memory else 0.0)

    def find_bridge(self, current, following, tracks):
        """Il brano che si lega bene sia al primo sia al secondo."""
        best, found = 0.0, None

        for track in tracks:
            if track["id"] in (current["id"], following["id"]) or (
                track["id"] in self.last_tracks or not analysis_of(track)
            ):
                continue

            first, second = self.link(current, track), self.link(
                track, following
            )

            if first[0] and second[0] and first[1] + second[1] > best:
                best, found = first[1] + second[1], track

        return found

    def choose_next(self, current, tracks):
        available = {
            track["id"]: track for track in tracks
            if analysis_of(track)
            and track["id"] != (current or {}).get("id")
        }

        # Prima di tutto le richieste dell'utente.
        for track_id in self.queue + self.setlist:
            if track_id in available:
                return available[track_id]

        if not available:
            return None

        if self.memory:
            # I brani che non gli piacciono solo se non c'è altro.
            available = {
                track_id: track for track_id, track in available.items()
                if self.memory.taste(track_id) >= 0
            } or available

        fresh = {
            track_id: track for track_id, track in available.items()
            if track_id not in self.last_tracks
        }

        if not fresh:
            # Tutti già suonati: riparte da quelli sentiti meno di recente.
            order = [i for i in self.last_tracks if i in available]
            fresh = {
                i: available[i] for i in order[:max(1, len(order) // 2)]
            }

        goal = self.energy_goal(list(fresh.values())) if self.rising else None
        ranked = sorted(
            (
                (self.score_track(current, t, goal) + (
                    0.06 * self.memory.taste(t["id"]) if self.memory else 0.0
                ) + (
                    # Con gli stem si possono fare passaggi veri.
                    0.1 if self.options["creative"]
                    and t.get("stems_separated") else 0.0
                ), t) for t in fresh.values()
            ),
            key=lambda item: item[0],
            reverse=True
        )
        best = ranked[0][0]
        close = [item for item in ranked[:3] if item[0] >= best - 0.08]
        return random.choice(close)[1]

    def mark_played(self, track):
        """Da chiamare quando un brano inizia davvero a suonare."""
        track_id = track["id"]
        self.step += 1

        if track_id in self.queue:
            self.queue.remove(track_id)

        if track_id in self.setlist:
            self.setlist.remove(track_id)

        if track_id in self.last_tracks:
            self.last_tracks.remove(track_id)

        self.last_tracks.append(track_id)

    @staticmethod
    def _song(track):
        """Titolo e artista senza il "(1)" dei file doppi."""
        title = re.sub(r"\s*\(\d{1,2}\)$", "", str(track.get("title", "")))
        return title.casefold(), str(track.get("artist", "")).casefold()

    def played_among(self, tracks, everything):
        """
        Id dei brani già suonati in questa serata, comprese le copie dello
        stesso file. "everything": tutta la libreria.
        """
        done = set(self.last_tracks)
        songs = {}

        for track in everything:
            if track["id"] in done:
                songs.setdefault(self._song(track), []).append(
                    float(track.get("duration") or 0)
                )

        return {
            t["id"] for t in tracks if t["id"] in done or any(
                abs(length - float(t.get("duration") or 0)) < 2
                for length in songs.get(self._song(t), ())
            )
        }

    def best_mashup_partner(self, base, tracks):
        """Il brano la cui voce sta meglio sopra la base indicata."""
        here = analysis_of(base)

        def score(track):
            other = analysis_of(track)
            _, distance = match_tempo(
                float(here.get("bpm") or 0), float(other.get("bpm") or 0)
            )
            shift = vocal_shift(track, base)
            vocals = Grid(track).vocals
            return (
                -4.0 * distance - 0.05 * abs(shift)
                + 0.5 * sum(vocals) / len(vocals)
                + (0.2 if Grid(track).stable else 0.0)
            )

        options = [
            t for t in tracks if t["id"] != base["id"] and analysis_of(t)
        ]
        return max(options, key=score) if options else None

    # --------------------------------------------------
    # PROGETTO DELLA TRANSIZIONE
    # --------------------------------------------------

    def _whim(self, *what):
        """
        Numero fra 0 e 1 che cambia a ogni serata e a ogni passaggio, ma
        resta uguale se lo stesso passaggio viene ricalcolato.
        """
        text = "|".join(str(x) for x in (
            self.mood, len(self.last_tracks), *self.recent_styles[-3:], *what
        ))
        return int(hashlib.md5(text.encode()).hexdigest()[:8], 16) / 2 ** 32

    def _choose_ending(self, pair, smooth, creative, singing, full=True):
        """Il finale meno sentito di recente, adatto al carattere."""
        if not creative:
            return "roll"

        values = dict(ENDING_VALUES)

        if smooth == SMOOTH:
            values = {"clean": 0.6, "echo": 0.55, "fill": 0.3}
        if not singing:
            values.pop("voice", None)
        if not full:
            # Il brano è già quasi vuoto: serve qualcosa che lo riempia.
            values = {"roll": 0.6, "fill": 0.5}

        for ending in values:
            values[ending] += 0.3 * self._whim(ending, *pair)
        for cost, ending in zip(
            (0.8, 0.5, 0.3, 0.15), reversed(self.recent_endings)
        ):
            if ending in values:
                values[ending] -= cost
        return max(values, key=values.get)

    def _rank_styles(
        self, sync, stems, key_ok, remix, immediate, requested, ride,
        smooth=1, only=None, shift=0, bias=None, creative=0, steady=True,
        pair=(), cross=False
    ):
        """
        Tecniche adatte ai due brani, dalla migliore: [(stile, motivo)].
        L'ultima è sempre eseguibile; le altre possono essere scartate se
        nel punto scelto manca ciò che serve (voce, parte forte).
        """
        safe = "echo_out" if not sync else (
            "stem_swap" if stems else "bass_swap" if key_ok else "filter"
        )

        if requested in STYLES:
            if requested in SYNC_SHOWS and not stems:
                return [
                    ("chop_drop", "Mancano gli stem su uno dei brani: faccio "
                                  "la versione che campiona il brano "
                                  "intero."),
                    (safe, "Manca troppo poco alla fine: uso una tecnica più "
                           "breve.")
                ]
            if requested in STEM_ONLY and not stems:
                return [(
                    "bass_swap" if sync and requested != "acapella_out"
                    else "echo_out",
                    "Mancano gli stem su uno dei brani: uso la tecnica più "
                    "vicina a quella richiesta."
                )]
            if requested in SHOWS:
                if requested in SYNC_SHOWS and not (sync and steady):
                    return [
                        ("chop_drop", "I tempi non si possono sovrapporre: "
                                      "faccio la versione che funziona con "
                                      "tempi diversi."),
                        ("echo_out", "Manca troppo poco alla fine: uso un "
                                     "echo out.")
                    ]
                return [
                    (requested, "Tecnica scelta da te."),
                    (safe, "Manca troppo poco alla fine per quella tecnica: "
                           "ne uso una più breve.")
                ]
            if requested == "key_ride" and sync and not shift:
                return [(
                    safe,
                    "Le tonalità vanno già d'accordo: non serve cambiarle."
                    if key_ok else
                    "Per queste tonalità un piccolo ritocco non basta: uso "
                    "un'altra tecnica."
                )]
            if requested == "key_ride" and not sync and ride:
                return [
                    (
                        "tempo_ride",
                        "Anche i tempi sono diversi: prima li avvicino poco "
                        "a poco, poi i brani suonano insieme."
                    ),
                    ("echo_out", "Manca troppo poco alla fine per "
                                 "avvicinare i tempi: uso un echo out.")
                ]
            if requested in RIDE_BLENDS and not sync and ride:
                return [
                    (
                        "tempo_ride",
                        "I tempi sono diversi: prima li avvicino poco a "
                        "poco, poi faccio la transizione che hai scelto."
                    ),
                    ("echo_out", "Manca troppo poco alla fine per "
                                 "avvicinare i tempi: uso un echo out.")
                ]
            if requested in BLENDS and not sync:
                return [(
                    "echo_out",
                    "I tempi sono troppo diversi per sovrapporre i brani: "
                    "uso un echo out."
                )]
            if requested == "tempo_ride":
                if not ride:
                    return [(
                        safe,
                        "Il cambio graduale di tempo qui non riesce: i tempi "
                        "sono troppo lontani o uno dei brani non è regolare."
                    )]
                return [
                    (requested, "Tecnica scelta da te."),
                    (safe, "Manca troppo poco alla fine per un cambio "
                           "graduale di tempo: uso un'altra tecnica.")
                ]
            if requested == "acapella_out":
                return [
                    (requested, "Tecnica scelta da te."),
                    (safe, "In quel punto non canta nessuno: l'acapella "
                           "suonerebbe vuota, uso un'altra tecnica.")
                ]
            return [(requested, "Tecnica scelta da te.")]

        lively = self.energy_target >= 0.5
        calm = self.energy_target < 0.4

        if not sync:
            values = {
                "echo_out": 1.0, "reverb_out": 1.0, "riser": 0.85,
                "drop": 0.85, "spinback": 0.75, "gate": 0.8, "cut": 0.7,
                "scratch": 0.75
            }
            if stems:
                values["acapella_out"] = 0.95
            if ride and not immediate:
                # L'unico modo per sovrapporre davvero due tempi lontani.
                values["tempo_ride"] = 1.7 if smooth == SMOOTH else 1.4
        elif remix and stems:
            # Il remix continuo vive di intrecci lunghi.
            values = {"stem_swap": 1.0, "drum_swap": 0.7}
            if key_ok:
                values["double_drop"] = 0.95
        elif stems and key_ok:
            values = {
                "stem_swap": 1.0, "double_drop": 0.95, "call_response": 0.65,
                "acapella_out": 0.6, "dual_filter": 0.5, "drop": 0.45
            }
        elif stems:
            values = {
                "stem_swap": 0.95, "drum_swap": 1.0, "acapella_out": 0.8,
                "dual_filter": 0.6, "call_response": 0.5, "drop": 0.45
            }
        elif key_ok:
            values = {
                "bass_swap": 1.0, "double_drop": 0.85, "dual_filter": 0.6,
                "call_response": 0.6, "drop": 0.45
            }
        else:
            values = {
                "filter": 1.0, "dual_filter": 0.95, "call_response": 0.5,
                "echo_out": 0.5, "drop": 0.45
            }

        if sync and not (remix and stems):
            # Ogni tanto un effetto, anche quando si potrebbe sovrapporre.
            values.update(
                riser=0.5, reverb_out=0.35, gate=0.35, spinback=0.3,
                scratch=0.35
            )

        if creative and not stems:
            # Senza stem si campiona il brano intero.
            for style in WHOLE_SHOWS:
                values[style] = (1.15 if creative == 2 else 0.8) - (
                    (0.3 if smooth == SMOOTH else 0.0)
                    + (0.3 if calm else 0.0)
                )

        if creative and stems:
            for style, value in SHOW_VALUES.items():
                if style in SYNC_SHOWS:
                    if not (sync and steady) or (
                        style in ("mash_build", "voice_first")
                        and not key_ok
                    ):
                        continue
                elif style == "genre_bridge":
                    # Due ritmi uguali non hanno bisogno di un ponte.
                    if not steady or (sync and not cross):
                        continue
                elif sync:
                    # Pensati per tempi diversi: qui solo per variare.
                    value -= 0.6
                # La sospensione è l'unico spettacolo tranquillo.
                gentle = style == "suspend"
                values[style] = value - (
                    (0.6 if creative == 1 else 0.3)
                    + (0.3 if smooth == SMOOTH and not gentle else 0.0)
                    + (0.4 if calm and not gentle else 0.0)
                )

        if sync and shift:
            # Rende possibile una sovrapposizione vera.
            values["key_ride"] = 1.1

        # Nessuna scelta equivale alle impostazioni consigliate.
        allowed = only or self.allowed_styles or DEFAULT_STYLES

        if "stem_swap" in values and "stem_swap" not in allowed:
            # Al suo posto il blend classico più adatto.
            values.setdefault(
                "bass_swap" if key_ok else "filter", values["stem_swap"]
            )

        # Fuori dalle scelte normali: si usano solo se attivate a mano.
        values.setdefault("brake", 0.5)
        values.setdefault("crossfade", 0.4)

        if immediate:
            # Le parti forti si allineano solo potendo scegliere il punto.
            values.pop("double_drop", None)

        values = {k: v for k, v in values.items() if k in allowed}

        if calm and "reverb_out" in values:
            values["reverb_out"] += 0.2

        for style in (
            "double_drop", "call_response", "cut", "drop",
            "riser", "spinback", "gate", "scratch"
        ):
            if style in values:
                if calm and style == "drop":
                    # Raro, ma evita di ripetere sempre l'echo out.
                    values[style] -= 0.3
                elif calm:
                    del values[style]
                elif lively:
                    values[style] += 0.1

        for style in SHARP:
            if style in values and smooth != 1:
                values[style] += (
                    -SHARP[style] if smooth == SMOOTH else SHARP[style] / 3
                )

        if creative:
            # Le tecniche che si adattano sempre salgono abbastanza da
            # alternarsi agli spettacoli.
            for style in values:
                if style not in SHOWS + ("brake", "crossfade") and (
                    values[style] >= 0.3
                ):
                    values[style] += 0.45 * (1.0 - min(1.0, values[style]))
                values[style] += WHIM * creative * (
                    self._whim(style, *pair) - 0.5
                )

        if cross:
            for style, amount in CROSS_GENRE.items():
                if style in values:
                    values[style] += amount

        # Ciò che l'utente ha votato bene o male.
        for style, amount in (bias or {}).items():
            if style in values:
                values[style] += amount

        if len(values) < 2:
            # Poche scelte adatte: vanno bene anche le altre attivate.
            for style in STYLES:
                if style in allowed and (sync or style not in BLENDS) and (
                    stems or style not in STEM_ONLY
                ) and (style != "tempo_ride" or ride) and (
                    style != "key_ride" or shift
                ):
                    values.setdefault(style, 0.2)

        for cost, style in zip(REPEAT_COST, reversed(self.recent_styles)):
            if style in values:
                # Con carattere morbido la qualità conta più della varietà.
                values[style] -= cost * (0.6 if smooth == SMOOTH else 1.0)

        for cost, style in zip(FAMILY_COST, reversed(self.recent_styles)):
            for other in FAMILIES.get(FAMILY_OF.get(style), ()):
                if other in values and other != style:
                    values[other] -= cost * (0.6 if smooth == SMOOTH else 1)

        order = sorted(values, key=values.get, reverse=True)
        ranked = [
            (style, self._reason(style, sync, key_ok)) for style in order
        ]
        # In fondo una riserva sempre eseguibile: l'acapella non lo è,
        # perché richiede che qualcuno canti.
        reserve = [
            item for item in ranked if item[0] not in (
                "acapella_out", "double_drop", "riser", "tempo_ride",
                "scratch"
            ) + SHOWS
        ] or [
            item for item in ranked
            if item[0] not in ("acapella_out", "tempo_ride") + SHOWS
        ] or [(
            safe,
            "Nessuna delle transizioni che hai scelto è adatta a questi due "
            "brani: uso " + STYLES[safe].split(" (")[0].lower() + "."
        )]
        return ranked + reserve[:1]

    @staticmethod
    def _reason(style, sync, key_ok):
        if style == "stem_swap" and not key_ok:
            return (
                "Tempo compatibile ma tonalità lontane: intreccio le "
                "batterie senza sovrapporre le armonie."
            )
        if style in ("echo_out", "cut") and sync:
            return "Un cambio netto sulla battuta, per variare."
        if style == "filter" and key_ok:
            return "Il brano uscente si svuota mentre entra il nuovo."
        if style == "bass_swap" and not key_ok or (
            style == "drum_swap" and key_ok
        ):
            return "Tempi compatibili: i brani si sovrappongono a tempo."
        return REASONS[style]

    @staticmethod
    def _rise(grid, bar):
        """Quanto cresce il brano in quella battuta (la parte forte)."""
        return (
            grid.mean(grid.energy, bar, 4)
            - grid.mean(grid.energy, bar - 4, 4)
        )

    @staticmethod
    def _steady(style, a, b, start, entry, bars, span):
        """Falso se, senza un ritmo chiaro, i brani non starebbero insieme."""
        return style not in BLENDS + ("tempo_ride",) or min(
            a.reliable(start, bars), b.reliable(entry, span)
        ) >= 0.6

    def _fits(self, style, a, b, start, entry, bars, span, target):
        """Vero se nel punto scelto c'è ciò che la tecnica richiede."""
        if not self._steady(style, a, b, start, entry, bars, span):
            return False

        if style in SHOWS:
            lead = int(span * SWAP_AT.get(style, 0.0))
            if bars < 8 or a.time(start + bars) > a.duration or (
                # Dopo tanta attesa deve arrivare una parte forte.
                b.mean(b.energy, entry + lead, 8) < 0.5
            ):
                return False
            if style in (
                "mash_build", "vocal_loop", "vocal_tease"
            ) and b.mean(
                b.energy, entry + lead // 2, lead // 2
            ) < 0.45:
                # Base troppo vuota per reggere la voce.
                return False
            if style in ("mash_build", "drum_battle"):
                # La voce che esce tiene insieme le due basi.
                return a.mean(
                    a.vocals, start + bars // 4, bars // 4
                ) > (0.4 if style == "mash_build" else 0.25)
            if style == "voice_first":
                # Nel tratto centrale deve cantare davvero.
                return b.mean(
                    b.vocals, entry + lead // 3, max(1, lead // 3)
                ) > 0.45
            if style == "vocal_loop":
                return a.mean(a.vocals, start - 4, 12) > 0.35
            return True

        if style == "acapella_out":
            sung = a.vocals[start + bars // 4:start + bars // 2]
            return bool(sung) and min(sung) > 0.35 and (
                sum(sung) / len(sung) > 0.55
            )

        if style == "tempo_ride":
            # Serve il tempo per la rampa e per la sovrapposizione.
            return bars >= 16 and a.time(start + bars) <= a.duration

        if style == "scratch":
            # Dopo lo scratch il nuovo brano deve partire deciso.
            return b.mean(b.energy, entry, 4) > 0.5

        if style == "riser":
            # Tanta attesa ha senso solo se poi arriva una parte forte.
            return b.mean(b.energy, entry, 8) > 0.6

        if style == "double_drop":
            strong_a, strong_b = start + bars // 2, entry + span // 2
            return (
                bars >= 8
                and abs(a.time(start) / max(1.0, a.duration) - target) < 0.25
                and self._rise(a, strong_a) > 0.08
                and self._rise(b, strong_b) > 0.08
                and a.mean(a.energy, strong_a, 8) > 0.6
                and b.mean(b.energy, strong_b, 8) > 0.6
            )

        return True

    @staticmethod
    def _held(voice, seconds):
        """Vero se la voce è tenuta attraverso quel punto."""
        spot = int(seconds * 20)
        around = voice[max(0, spot - 3):spot + 3]
        return len(around) == 6 and float(min(around)) > 0.35

    def _find_exit(self, grid, bars, style, earliest, target, voice=None):
        """
        Battuta in cui iniziare a uscire. Finché il brano uscente regge il
        mix deve avere energia; può calare solo dopo il cambio.
        """
        # Fin dove il brano uscente è protagonista.
        share = {
            "double_drop": 0.85, "call_response": 0.75, "tempo_ride": 0.75
        }.get(
            style, INCOMING_AT.get(style, SWAP_AT.get(style, 0.5))
        )
        lead = max(1, int(round(bars * share)))
        first = max(0, math.ceil(grid.position(earliest)))
        limit = min(grid.last, grid.count) - bars
        options = [
            bar for bar in range(first, limit + 1)
            if (bar - grid.phrase) % 8 == 0
        ]

        if not options:
            # Brano quasi finito: prima battuta disponibile.
            return first

        def score(bar):
            place = grid.time(bar) / max(1.0, grid.duration)
            carried = grid.energy[bar:bar + lead]
            before = min(carried) if carried else 0.0
            after = grid.mean(grid.energy, bar + lead, 8)
            extra = 2.0 * grid.reliable(bar, bars) - 2.0

            if voice is not None and style != "crossfade":
                # Nel botta e risposta questo brano canta fino in fondo.
                leaves = 1.0 if style == "call_response" else (
                    drop_point(style)
                )
                if self._held(voice, grid.time(bar + bars * leaves)):
                    extra -= HELD_COST

            if style == "acapella_out":
                sung = grid.vocals[bar + bars // 4:bar + bars // 2]
                extra += 1.2 * min(sung) if sung else 0.0
            elif style == "double_drop":
                extra += 3.0 * max(0.0, self._rise(grid, bar + bars // 2))

            return extra + (
                -3.0 * abs(place - target)
                + 1.5 * min(before, 0.8)
                - 0.4 * after
            )

        return max(options, key=score)

    @staticmethod
    def _length_of(style, key_ok, remix, options):
        """Durata in battute secondo tecnica, carattere e richieste."""
        smooth = options["smooth"]
        bars = STYLE_BARS[style]

        if style in FIXED_BARS:
            return bars

        if style == "stem_swap":
            bars = (32 if remix else 16) if key_ok else (16 if remix else 8)

        if smooth == SMOOTH:
            bars = max(bars, SMOOTH_BARS.get(style, 0))

            if style == "stem_swap":
                bars = 32 if key_ok else 16
            elif style in ("filter", "dual_filter") and key_ok:
                bars = 16
        elif smooth == 0 and style in BLENDS:
            bars = max(8, bars // 2)

        if style in SHOWS:
            # Quattro fasi: contano i gruppi di otto battute.
            wanted = options["bars"] or bars * options["length"]
            return max(8, min(32, 8 * int(round(wanted / 8))))

        # Il cambio di tempo ha bisogno di rampa e sovrapposizione.
        shortest = 16 if style == "tempo_ride" else (
            8 if style in ("double_drop", "call_response") else 4
        )
        wanted = options["bars"] or bars * options["length"]

        if style == "drop":
            # I suoi loop funzionano a gruppi di cinque battute.
            return max(5, min(20, 5 * int(round(wanted / 5))))

        return max(shortest, min(64, int(wanted)))

    @staticmethod
    def _find_entry(grid, bars, style, level=None):
        """
        Battuta da cui far entrare il nuovo brano. Nei blend la parte forte
        deve arrivare al momento dello scambio, nei tagli subito.
        """
        lead = int(bars * SWAP_AT.get(style, 0.0))
        limit = min(int(grid.count * 0.45), grid.last - bars - 16)
        places = range(0, max(1, limit + 1))
        # A inizio frase deve cadere il cambio, non l'ingresso nascosto.
        options = [
            bar for bar in places if (bar + lead - grid.phrase) % 8 == 0
        ] or [
            bar for bar in places if (bar - grid.phrase) % 8 == 0
        ] or [0]

        def score(bar):
            arrival = bar + lead
            rise = (
                grid.mean(grid.energy, arrival, 4)
                - grid.mean(grid.energy, arrival - 4, 4)
            )
            value = (
                (3.0 if style == "double_drop" else 1.0) * rise
                + 0.7 * grid.mean(grid.energy, arrival, 8)
                - 0.9 * bar / grid.count
            )
            value -= 2.0 * (1.0 - grid.reliable(bar, bars))

            if style in SYNC_SHOWS and style != "fake_drop":
                # Già prima del drop il nuovo brano fa da base.
                value += 1.2 * grid.mean(
                    grid.vocals if style == "voice_first" else grid.energy,
                    bar + lead // 3, lead - lead // 3
                )
            elif lead:
                value -= 0.5 * grid.mean(grid.vocals, bar, lead)
            if level is not None:
                # Niente sbalzi: il nuovo brano arriva con la stessa forza.
                value -= 0.6 * abs(
                    level - grid.mean(grid.energy, arrival, 8)
                )
                # Da quando resta solo non deve svuotarsi all'improvviso.
                alone = grid.energy[arrival:max(bar + bars, arrival + 4) + 4]
                value += 1.5 * min(min(alone, default=0.0), 0.8)
            return value

        return max(options, key=score)

    def plan_transition(
        self, current, following, position=0.0, stems=False,
        remix=False, immediate=False, rate=1.0
    ):
        """
        Progetta la transizione dal brano corrente al successivo.

        immediate: l'utente vuole cambiare adesso (prossima battuta).
        rate: velocità attuale del brano corrente.
        """
        a, b = Grid(current), Grid(following)
        # Il remix continuo cambia brano più spesso.
        target = min(self.exit_target, 0.5) if remix else self.exit_target
        earliest = position + (0.3 if immediate else 4.0) * rate

        # Tempo dei due brani più o meno dove si incontreranno.
        bpm_a = a.tempo(max(0.0, min(
            a.count - 16.0, a.position(
                earliest if immediate else max(earliest, target * a.duration)
            )
        )), 16)
        near_b = b.tempo(4, 32)
        bpm_b, _ = match_tempo(bpm_a * rate, near_b)
        # Beat del secondo brano per ogni beat del primo (1, 2 o mezzo).
        ratio = near_b / bpm_b
        stretch = abs(bpm_a * rate / bpm_b - 1.0)
        limit = REMIX_STRETCH if remix else MAX_STRETCH
        sync = a.stable and b.stable and stretch <= limit

        harmony = harmony_of(current, following)
        key_ok = harmony >= 0.8

        options = {**self.options, **self.next_options}
        smooth = options["smooth"]
        only = options["styles"]
        requested = self.next_style or (
            None if only else self.preferred_style
        )
        kept = self.memory.kept(
            current["id"], following["id"]
        ) if self.memory and not (
            self.next_style or self.next_options or immediate or remix
        ) else None

        if kept and kept["style"] in STYLES:
            # Il passaggio tra questi due brani l'ha già scelto l'utente.
            requested = kept["style"]
            options.update(kept["options"])
            smooth, only = options["smooth"], None

        chosen = (requested, options["blend"])

        # Semitoni da dare al nuovo brano per intonarlo a questo.
        shift = tune_shift(current, following) if a.stable and b.stable and (
            "key_ride" in (only or self.allowed_styles or DEFAULT_STYLES)
            or "key_ride" in chosen
        ) else 0
        tuned = key_ok or bool(shift)

        # I due tempi si possono avvicinare poco a poco?
        ride = a.stable and b.stable and (
            abs(math.log(bpm_a * rate / bpm_b)) <= math.log(MAX_RIDE)
        )
        # Come sovrapporre i brani una volta raggiunto il tempo comune.
        blend = (
            ("stem_swap" if tuned else "drum_swap") if stems
            else ("bass_swap" if tuned else "filter")
        )

        for choice in (options["blend"], requested):
            if choice in RIDE_BLENDS and (
                stems or choice not in STEM_ONLY
            ):
                blend = choice

        pair = (current["id"], following["id"])
        grooves = (groove_of(current), groove_of(following))
        cross = all(grooves) and grooves[0] != grooves[1]
        ranked = self._rank_styles(
            sync, stems, key_ok, remix, immediate, requested, ride,
            smooth, only, shift, self.memory.style_bias(
                current["id"], following["id"]
            ) if self.memory else None,
            options["creative"], not (a.variable or b.variable),
            pair, cross
        )

        # La riserva si usa comunque, purché il ritmo sia chiaro.
        reserve = len(ranked) - 1

        if (a.variable or b.variable) and ranked[-1][0] in BLENDS:
            ranked.append((
                "echo_out",
                "Qui il ritmo di uno dei brani non è chiaro: meglio un "
                "cambio con l'eco."
            ))

        for index, (style, reason) in enumerate(ranked):
            # Il cambio di tonalità si muove come la sovrapposizione che usa.
            form = blend if style == "key_ride" else style
            bars = self._length_of(
                form, key_ok or form != style, remix, options
            )

            if immediate and not options["bars"]:
                bars = min(bars, 16 if (
                    style == "tempo_ride" or options["length"] > 1
                ) else 8)

            if immediate:
                start_bar = max(0, math.ceil(a.position(earliest)))
            else:
                start_bar = self._find_exit(
                    a, bars, form, earliest, target,
                    self.voices.get(current["id"]) if stems else None
                )

            # Se manca poco alla fine accorcia, mantenendo battute intere.
            room = int((a.duration - a.time(start_bar)) / a.bar)

            while (
                style in BLENDS + (
                    "crossfade", "acapella_out", "tempo_ride",
                    "echo_out", "reverb_out"
                )
                and bars > (16 if style == "tempo_ride" else 4)
                and bars > room
            ):
                bars //= 2

            # Le battute di B durano diversamente se il tempo è doppio/metà.
            # Nel cambio graduale B suona solo nella seconda metà.
            shared = bars // 2 if style == "tempo_ride" else bars
            span = max(1, int(round(shared * ratio)))
            level = a.mean(
                a.energy, start_bar + bars // 2 - 4, 4
            ) if smooth == SMOOTH else None
            entry_bar = self._find_entry(
                b, span, blend if style == "tempo_ride" else form, level
            )

            if index == len(ranked) - 1 or (
                index == reserve and self._steady(
                    style, a, b, start_bar, entry_bar, bars, span
                )
            ) or self._fits(
                style, a, b, start_bar, entry_bar, bars, span, target
            ):
                break

        solo = bars - shared

        # Tempo esatto nel punto scelto.
        if a.variable:
            bpm_a = a.tempo(start_bar, 4 if style == "tempo_ride" else bars)
        if b.variable:
            bpm_b = b.tempo(entry_bar, span) / ratio

        stretch = abs(bpm_a * rate / bpm_b - 1.0)
        follow = (a.variable or b.variable) and (
            style in BLENDS or style == "tempo_ride"
        )
        extras = tuple(options["extras"] or ())
        order = options["order"] if (
            style == "stem_swap"
            or style in ("tempo_ride", "key_ride") and blend == "stem_swap"
        ) else None
        name = STYLES[style]
        # Se le armonie non si sovrappongono, il ritocco non serve.
        pitch = shift if style == "key_ride" or (
            style == "tempo_ride" and blend != "drum_swap"
        ) else 0

        if pitch and style == "tempo_ride":
            name = "Cambio graduale di tempo e tonalità"

        if style == "tempo_ride" and requested in RIDE_BLENDS or (
            style == "key_ride" and options["blend"] == blend
        ):
            name += " + " + STYLES[blend].split(" (")[0].lower()
        if order:
            name = name.split(" (")[0] + " (nell'ordine scelto da te)"
        if extras:
            name += " con " + " e ".join(EXTRAS[item] for item in extras)

        if cross and style in CROSS_GENRE and CROSS_GENRE[style] > 0 and (
            not requested
        ):
            reason = (
                f"Da {current['genre']} a {following['genre']}. " + reason
            )

        duration = bars * 240.0 / (bpm_a * rate)

        if style == "tempo_ride":
            path = TempoRide(bars, bpm_a * rate, bpm_b)
            duration = path.duration
            reason += (
                f" Da {path.start:.0f} a {path.meeting:.0f} BPM, senza "
                "cambiare l'intonazione."
            )

        if pitch:
            size = "1 semitono" if abs(pitch) == 1 else "2 semitoni"
            reason += (
                f" «{following['title']}» entra {size} "
                f"{'sopra' if pitch > 0 else 'sotto'}, poi torna piano alla "
                "sua tonalità."
            )

        lead = int(span * SWAP_AT.get(style, 0.0))
        plan = {
            # Per il campionatore: variazioni sempre uguali fra gli stessi
            # brani, semitoni per intonare le voci, voce nuova da sola.
            "seed": int(hashlib.md5(
                f"{self.mood}{pair}{len(self.last_tracks)}".encode()
            ).hexdigest()[:8], 16),
            "chop_shift": max(-3, min(3, (
                vocal_shift(current, following) if style == "vocal_loop"
                else vocal_shift(following, current)
            ))),
            "voice_alone": min(b.vocals[
                entry_bar + max(0, lead - max(1, int(round(2 * ratio)))):
                entry_bar + lead
            ] or [0.0]) > 0.5,
            # Un passaggio salvato torna con il finale che si è ascoltato.
            "ending": (kept or {}).get("ending") or self._choose_ending(
                pair, smooth, options["creative"],
                b.mean(b.vocals, entry_bar, 24) > 0.3,
                style not in SHOWS or (
                    a.mean(a.energy, start_bar + int(
                        bars * drop_point(style)
                    ) - 2, 2) if style in FREE_SHOWS
                    else b.mean(b.energy, entry_bar + lead - 2, 2)
                ) > 0.45
            ),
            # Disegno della batteria per il ponte fra generi.
            "grooves": tuple(
                name or ("club" if tempo >= 118 else "urban")
                for name, tempo in zip(grooves, (bpm_a * rate, near_b))
            ),
            "garnish": bool(options["creative"]) and style not in SHOWS,
            "pitch": pitch,
            "keep_key": follow or key_ok and sync and style in BLENDS and (
                stretch > PITCH_SAFE
            ),
            # Il motore insegue il tempo beat per beat.
            "follow": follow,
            "beat_ratio": ratio,
            "style": style,
            "blend": blend,
            "smooth": smooth,
            "extras": extras,
            "order": order,
            "style_name": name,
            "bars": bars,
            "start_time": a.time(start_bar),
            "entry_time": max(0.0, b.time(entry_bar)),
            "bpm_a": bpm_a,
            "bpm_b": bpm_b,
            "sync": sync or (
                style in INCOMING_AT
                and stretch <= MAX_STRETCH
            ),
            "stems": bool(stems),
            "key_ok": key_ok or bool(pitch),
            "key_score": harmony,
            # La voce da sola sulla batteria funziona solo se si canta.
            "acapella": a.mean(
                a.vocals, start_bar + solo + shared // 4,
                max(1, shared // 4)
            ) > 0.5,
            "stretch": stretch,
            "duration_seconds": duration,
            "reason": reason,
            "track_id": following["id"],
            "from_id": current["id"]
        }
        self.last_transition_plan = plan
        return plan

    def transition_started(self, plan):
        self.next_style = None
        self.next_options = {}
        self.recent_styles = (self.recent_styles + [plan["style"]])[
            -len(REPEAT_COST):
        ]
        if plan["style"] in SHOWS or plan.get("garnish"):
            self.recent_endings = (
                self.recent_endings + [plan.get("ending", "roll")]
            )[-4:]

    def plan_mashup(self, base, vocal, position=0.0):
        """Voce di un brano sopra la base di un altro, in fase di frase."""
        a, b = Grid(base), Grid(vocal)
        bpm_a = a.tempo(max(0.0, min(
            a.count - 32.0, a.position(position)
        )), 32)
        near_b = b.tempo(4, 32)
        bpm_b, distance = match_tempo(bpm_a, near_b)
        follow = (
            (a.variable or b.variable) and a.stable and b.stable
            and distance <= 0.15
        )

        # Prima frase in cui la voce canta davvero.
        phrases = [
            bar for bar in range(b.count - 8)
            if (bar - b.phrase) % 8 == 0
        ] or [0]
        entry = next(
            (bar for bar in phrases if b.mean(b.vocals, bar, 8) > 0.5),
            max(phrases, key=lambda bar: b.mean(b.vocals, bar, 8))
        )

        first = max(0, math.ceil(a.position(position + 0.3)))
        while (first - a.phrase) % 8:
            first += 1

        shift = vocal_shift(vocal, base)
        # L'accelerazione cambia anche l'intonazione: va compensata.
        # Se il motore insegue il tempo, l'intonazione la tiene ferma lui.
        if not follow:
            shift -= 12.0 * math.log2(bpm_a / bpm_b)

        return {
            "layer": True,
            "style": None,
            "bars": 1,
            "start_time": a.time(first),
            "entry_time": max(0.0, b.time(entry)),
            "bpm_a": bpm_a,
            "bpm_b": bpm_b,
            "follow": follow,
            "keep_key": follow,
            "beat_ratio": near_b / bpm_b,
            "sync": distance <= 0.15,
            "distance": distance,
            "vocal_shift": shift if distance <= 0.15 else 0.0
        }

    # --------------------------------------------------
    # SPIEGAZIONI
    # --------------------------------------------------

    def explain_choice(self, current, selected):
        if not selected:
            return "Non ho trovato un brano analizzato adatto."

        info = analysis_of(selected)
        text = (
            f"{selected.get('title', 'Brano')}: "
            f"{float(info.get('bpm') or 0):.0f} BPM, "
            f"{info.get('key', '?')}, "
            f"energia {self.energy_of(selected) * 100:.0f}/100"
        )

        if selected["id"] in self.queue:
            return text + ". L'hai chiesto tu."
        if selected["id"] in self.setlist:
            return text + ". È il prossimo in scaletta."

        if current:
            here = analysis_of(current)
            _, distance = match_tempo(
                float(here.get("bpm") or 0), float(info.get("bpm") or 0)
            )
            harmony = harmony_of(current, selected)
            tempo = (
                "tempo quasi identico" if distance <= 0.03
                else "tempo agganciabile" if distance <= MAX_STRETCH
                else "tempo da raggiungere poco a poco"
                if distance <= MAX_RIDE - 1.0
                and Grid(current).stable and Grid(selected).stable
                else "tempo diverso"
            )
            tone = (
                "tonalità compatibile" if harmony >= 0.8
                else "tonalità vicina" if harmony >= 0.5
                else "tonalità lontana"
            )
            text += f". Rispetto al brano attuale: {tempo}, {tone}"

        return text + "."

    @staticmethod
    def explain_transition(plan):
        if not plan:
            return "Non ho ancora preparato una transizione."

        return (
            f"{plan['style_name']}, {plan['bars']} battute "
            f"({plan['duration_seconds']:.0f} secondi). {plan['reason']}"
        )

    def reset_history(self):
        self.last_tracks.clear()
        self.step = 0
        self.recent_styles.clear()
        self.recent_endings.clear()
        self.last_transition_plan = None
