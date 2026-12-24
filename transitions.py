"""
Curve di automazione delle transizioni.

Ogni stile è una funzione pura del progresso (0..1): restituisce lo stato
del deck uscente e di quello entrante. Il motore audio la valuta a ogni
blocco e interpola i valori, quindi tutto resta agganciato alle battute.
"""

import math

NEUTRAL = {
    "gain": 1.0,
    "eq_bass": 1.0, "eq_mid": 1.0, "eq_high": 1.0,
    "vocals": 1.0, "drums": 1.0, "bass": 1.0, "other": 1.0,
    "filter": None,      # (modalità, quantità 0..1)
    "echo": 0.0,         # quanto segnale entra nell'echo
    "loop_beats": None,  # lunghezza del loop roll
    "speed": 1.0,        # moltiplicatore di velocità (negativo: indietro)
    "reverb": 0.0,       # quanto segnale entra nel riverbero
    "gate": None,        # (tagli per beat, profondità 0..1)
    "noise": 0.0,        # volume del rumore
    "sweep": 0.0         # altezza del rumore, 0 cupo .. 1 brillante
}

STYLES = {
    "stem_swap": "Scambio degli stem (batteria, basso, voce)",
    "bass_swap": "Blend con scambio dei bassi",
    "filter": "Filtro progressivo",
    "echo_out": "Echo out",
    "drop": "Loop roll e drop",
    "brake": "Brake (frenata del vinile)",
    "crossfade": "Dissolvenza semplice",
    "drum_swap": "Cambio di batteria",
    "double_drop": "Drop doppio",
    "call_response": "Botta e risposta",
    "dual_filter": "Filtro doppio",
    "acapella_out": "Acapella out (resta solo la voce)",
    "cut": "Taglio secco",
    "reverb_out": "Riverbero lungo",
    "spinback": "Spinback (vinile all'indietro)",
    "gate": "Gate ritmico",
    "riser": "Salita con rumore",
    "tempo_ride": "Cambio graduale di tempo",
    "key_ride": "Cambio di tonalità",
    "scratch": "Scratch",
    "mash_build": "Mashup, tensione e drop",
    "drum_battle": "Sfida di batterie",
    "fake_drop": "Finto drop",
    "vocal_loop": "Voce in loop",
    "vocal_tease": "Assaggio del ritornello",
    "chop_drop": "Voce tagliuzzata e drop",
    "tempo_morph": "Batteria che cambia tempo",
    "rewind": "Rewind e ripartenza",
    "voice_first": "Voce nuova sulla vecchia base",
    "genre_bridge": "Ponte di ritmo tra generi",
    "suspend": "Sospensione (note ferme nell'aria)"
}

# Spiegazione breve, per le impostazioni.
STYLE_HINTS = {
    "stem_swap": "Cambia prima la batteria, poi il basso, poi la voce. "
                 "Servono gli stem.",
    "bass_swap": "I brani si sovrappongono e i bassi si scambiano a metà.",
    "filter": "Il brano che esce si svuota mentre entra il nuovo.",
    "drum_swap": "La nuova batteria sotto il vecchio brano, poi cambia "
                 "tutto. Servono gli stem.",
    "double_drop": "Le parti forti dei due brani arrivano insieme.",
    "call_response": "I due brani si alternano ogni 1-2 battute.",
    "dual_filter": "Uno si chiude mentre l'altro si apre.",
    "echo_out": "Il brano sfuma in un'eco e parte il nuovo.",
    "drop": "Un loop sempre più corto, poi parte il nuovo brano.",
    "brake": "Il brano frena fino a fermarsi, come un vinile.",
    "crossfade": "Un brano cala mentre l'altro sale.",
    "acapella_out": "Resta solo la voce, poi entra il nuovo. Servono gli "
                    "stem.",
    "cut": "Passaggio istantaneo sulla battuta.",
    "reverb_out": "Il brano si scioglie in uno spazio enorme e il nuovo "
                  "emerge da sotto.",
    "spinback": "Il vinile gira veloce all'indietro, poi parte il nuovo.",
    "gate": "Il suono viene spezzettato a tempo, sempre più fitto.",
    "tempo_ride": "Il tempo cambia poco a poco, senza alterare la voce, "
                  "finché i brani suonano insieme.",
    "riser": "La tensione sale con un fruscio crescente, poi entra la parte "
             "forte.",
    "key_ride": "Il nuovo brano entra intonato al vecchio, poi torna piano "
                "alla sua tonalità.",
    "scratch": "Il nuovo brano viene graffiato a tempo sul vecchio, poi "
               "parte.",
    "mash_build": "La voce di uno sulla base dell'altro, poi rullata, un "
                  "attimo di vuoto e drop.",
    "drum_battle": "Le due batterie si sfidano sempre più in fretta sotto "
                   "la voce, poi drop.",
    "fake_drop": "La tensione sale, ma al posto del drop resta solo la voce "
                 "nuova. Il drop vero arriva dopo.",
    "vocal_loop": "Una frase del vecchio brano diventa un loop sempre più "
                  "corto mentre sotto cresce il nuovo.",
    "vocal_tease": "La voce del nuovo brano, rimontata a tempo, annuncia "
                   "il ritornello prima del drop.",
    "chop_drop": "La voce del nuovo brano suona a pezzetti sul vecchio, poi "
                 "rullata e drop. Per tempi diversi.",
    "tempo_morph": "Resta una batteria che accelera o rallenta fino al "
                   "tempo del nuovo brano. Per tempi diversi.",
    "rewind": "Il disco torna indietro come alle serate, un attimo di vuoto "
              "e si riparte. Per tempi diversi.",
    "voice_first": "Il nuovo cantante entra sul ritmo che stai già ballando, "
                   "poi gli arriva sotto la sua base.",
    "genre_bridge": "Una batteria rimontata dai due brani passa dal ritmo di "
                    "un genere a quello dell'altro. Per generi diversi.",
    "suspend": "Il ritmo si ferma, restano le note sospese dei due brani e "
               "la voce nuova, poi si riparte. Unisce qualsiasi cosa."
}

# Passaggi in più fasi, con voci e batterie rimontate dal campionatore
# (performance.py). I primi richiedono tempi simili, gli altri no.
SYNC_SHOWS = (
    "mash_build", "drum_battle", "fake_drop", "vocal_loop", "vocal_tease",
    "voice_first"
)
FREE_SHOWS = (
    "chop_drop", "tempo_morph", "rewind", "genre_bridge", "suspend"
)
SHOWS = SYNC_SHOWS + FREE_SHOWS

# Come si arriva al drop: beat di vuoto prima del colpo. Cambiarli rende
# diverso lo stesso passaggio; che cosa si sente lo decide performance.py.
ENDINGS = {
    "roll": 1.0,     # rullata, vuoto e botta
    "voice": 2.0,    # tace tutto, resta una frase della voce nuova
    "fill": 0.0,     # stacco di batteria, senza vuoto
    "echo": 1.0,     # l'ultimo colpo si perde nell'eco
    "stop": 2.0,     # il vinile si ferma e riparte l'altro
    "clean": 0.0     # nessun effetto: si gira e il nuovo è già lì
}

# Stili che l'Auto DJ usa se l'utente non sceglie diversamente.
DEFAULT_STYLES = frozenset(STYLES) - {"brake", "crossfade"}

# Stili in cui i due brani suonano insieme: richiedono il beatmatch.
BLENDS = (
    "stem_swap", "bass_swap", "filter",
    "drum_swap", "double_drop", "call_response", "dual_filter", "key_ride"
) + SYNC_SHOWS

# Stili che lavorano sulle singole parti: servono gli stem di entrambi.
# Riescono anche campionando il brano intero, senza stem.
WHOLE_SHOWS = ("chop_drop", "rewind", "suspend")
STEM_ONLY = ("stem_swap", "drum_swap", "acapella_out") + tuple(
    style for style in SHOWS if style not in WHOLE_SHOWS
)

# Punto (0..1) in cui parte il brano entrante.
INCOMING_AT = {
    "echo_out": 0.5, "drop": 0.8, "brake": 0.5,
    "acapella_out": 0.5, "cut": 0.5,
    "reverb_out": 0.5, "spinback": 0.5, "gate": 0.5, "riser": 0.5,
    "tempo_ride": 0.5, "scratch": 0.5,
    "chop_drop": 0.75, "tempo_morph": 0.75, "rewind": 0.75,
    "genre_bridge": 0.75, "suspend": 0.75
}

# Punto (0..1) in cui il brano entrante prende il comando.
SWAP_AT = {
    "stem_swap": 0.5, "bass_swap": 0.5, "filter": 0.5, "dual_filter": 0.5,
    "double_drop": 0.5, "drum_swap": 0.75, "call_response": 0.0,
    "mash_build": 0.75, "drum_battle": 0.75, "fake_drop": 0.75,
    "vocal_loop": 0.75, "vocal_tease": 0.75, "voice_first": 0.75
}


def drop_point(style):
    """Punto (0..1) in cui il nuovo brano prende il comando."""
    return INCOMING_AT.get(style, SWAP_AT.get(style, 0.5))

# Carattere delle transizioni: 0 energiche, 1 normali, 2 morbide.
SMOOTH = 2
# Con carattere morbido ogni scambio si distende su questi beat (la metà
# se le tonalità stonano: due armonie insieme devono durare poco).
SMOOTH_BEATS = {
    "stem_swap": 8, "bass_swap": 8, "drum_swap": 6, "filter": 6,
    "dual_filter": 6, "double_drop": 2, "acapella_out": 4
}

# Effetti che si possono aggiungere a qualsiasi transizione.
EXTRAS = {
    "echo": "echo", "reverb": "riverbero", "filter": "filtro",
    "noise": "salita di rumore"
}

# Botta e risposta: chi suona in ciascun ottavo della transizione.
CALL_PATTERN = "BBAABABB"


def ramp(progress, start, end):
    """Salita morbida da 0 a 1 tra start ed end."""
    if progress <= start:
        return 0.0
    if progress >= end:
        return 1.0

    value = (progress - start) / (end - start)
    return value * value * (3.0 - 2.0 * value)


def _stem_swap(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    if plan.get("order"):
        # Ordine scelto dall'utente: una parte alla volta, a distanza
        # regolare.
        for index, name in enumerate(plan["order"]):
            place = 0.2 + 0.2 * index
            b[name] = ramp(p, place - beat / 2, place)
            a[name] = 1.0 - b[name]
        return a, b

    # La nuova batteria entra e, a un quarto, sostituisce la vecchia.
    b["drums"] = ramp(p, 0.0, 0.2)
    a["drums"] = 1.0 - ramp(p, 0.25 - beat, 0.25)

    if plan.get("key_ok"):
        # Armonia compatibile: gli strumenti si sovrappongono e la voce
        # uscente canta sulla nuova base (mashup).
        b["other"] = ramp(p, 0.25, 0.5)
        a["other"] = 1.0 - ramp(p, 0.4, 0.5)
        a["bass"] = 1.0 - ramp(p, 0.5 - beat / 2, 0.5)
        b["bass"] = ramp(p, 0.5 - beat / 4, 0.5)
        vocal_out = 0.75
    else:
        # Tonalità lontane: le due armonie non suonano mai insieme. Se si
        # canta, la voce resta sola sulla batteria per le ultime 2 battute.
        out = 0.5 - 8 * beat if plan.get("acapella") else 0.5
        a["other"] = a["bass"] = 1.0 - ramp(p, out - beat, out)
        b["other"] = b["bass"] = ramp(p, 0.5 - beat / 4, 0.5)
        vocal_out = 0.5

    a["vocals"] = 1.0 - ramp(p, vocal_out - beat, vocal_out)
    a["echo"] = 0.7 * ramp(p, vocal_out - 4 * beat, vocal_out - beat)
    b["vocals"] = ramp(p, vocal_out - beat / 2, vocal_out + beat / 2)
    return a, b


def _bass_swap(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    b["gain"] = ramp(p, 0.0, 0.3)
    b["eq_mid"] = 0.45 + 0.55 * ramp(p, 0.3, 0.55)
    b["eq_high"] = 0.6 + 0.4 * ramp(p, 0.1, 0.4)
    b["eq_bass"] = ramp(p, 0.5 - beat / 4, 0.5)

    a["eq_bass"] = 1.0 - ramp(p, 0.5 - beat / 2, 0.5)
    a["eq_mid"] = 1.0 - 0.7 * ramp(p, 0.45, 0.75)
    a["eq_high"] = 1.0 - 0.6 * ramp(p, 0.35, 0.7)
    a["gain"] = 1.0 - ramp(p, 0.6, 1.0)
    return a, b


def _filter(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Il passa-alto svuota il brano uscente e lascia spazio ai nuovi bassi.
    a["filter"] = ("highpass", 0.85 * ramp(p, 0.0, 0.8))
    a["eq_bass"] = 1.0 - ramp(p, 0.5 - beat / 2, 0.5)
    a["gain"] = 1.0 - ramp(p, 0.55, 0.95)
    a["echo"] = 0.5 * ramp(p, 0.6, 0.8)

    b["gain"] = ramp(p, 0.1, 0.45)
    b["eq_bass"] = ramp(p, 0.5 - beat / 4, 0.5)
    return a, b


def _soft_entry(p, beat):
    """
    Il nuovo brano emerge in poco più di una battuta. Parte già udibile:
    da zero lascerebbe un vuoto, perché quello uscente è ormai sottile.
    """
    b = dict(NEUTRAL)
    b["gain"] = 0.6 + 0.4 * ramp(p, 0.5, 0.5 + 5 * beat)
    b["eq_bass"] = 0.5 + 0.5 * ramp(p, 0.5, 0.5 + 3 * beat)
    return b


def _echo_out(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    if plan.get("smooth") == SMOOTH:
        # Il brano si allontana per gradi e finisce sotto al nuovo.
        a["filter"] = ("highpass", 0.4 * ramp(p, 0.2, 0.5 + 4 * beat))
        a["eq_bass"] = 1.0 - ramp(p, 0.5 - 2 * beat, 0.5 + beat)
        a["echo"] = 0.8 * ramp(p, 0.5 - 8 * beat, 0.5 - 2 * beat)
        a["gain"] = 1.0 - ramp(p, 0.5 - 2 * beat, 0.5 + 4 * beat)
        return a, _soft_entry(p, beat)

    a["filter"] = ("highpass", 0.5 * ramp(p, 0.1, 0.5))
    a["echo"] = 0.9 * ramp(p, 0.5 - 4 * beat, 0.5 - beat)
    # Il segnale diretto si chiude: resta solo la coda dell'echo.
    a["gain"] = 1.0 - ramp(p, 0.5 - beat / 4, 0.5)
    return a, b


def _drop(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Loop sempre più corto: 4 beat, 2, 1, mezzo. Poi il drop.
    for limit, length in ((0.4, 4), (0.6, 2), (0.7, 1), (0.8, 0.5)):
        if p < limit:
            a["loop_beats"] = length
            break

    a["filter"] = ("highpass", 0.7 * ramp(p, 0.2, 0.8))
    a["echo"] = 0.5 * ramp(p, 0.7, 0.8 - beat / 2)
    a["gain"] = 1.0 - ramp(p, 0.8 - beat / 4, 0.8)
    return a, b


def _brake(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    slowing = max(0.0, min(1.0, (p - 0.25) / 0.25))
    a["speed"] = max(0.02, 1.0 - slowing)
    a["gain"] = 1.0 - ramp(p, 0.42, 0.5)
    return a, b


def _crossfade(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    a["gain"] = 1.0 - ramp(p, 0.15, 1.0)
    b["gain"] = ramp(p, 0.0, 0.85)
    return a, b


def _drum_swap(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # La batteria nuova prende il posto della vecchia già dopo un ottavo e
    # accompagna a lungo il brano uscente; il resto cambia tutto insieme.
    b["drums"] = ramp(p, 0.0, 0.1)
    a["drums"] = 1.0 - ramp(p, 0.125 - beat / 2, 0.125)

    a["bass"] = a["other"] = 1.0 - ramp(p, 0.75 - beat / 2, 0.75)
    a["vocals"] = 1.0 - ramp(p, 0.75 - beat, 0.75)
    a["echo"] = 0.6 * ramp(p, 0.75 - 4 * beat, 0.75 - beat)
    b["bass"] = b["other"] = ramp(p, 0.75 - beat / 4, 0.75)
    b["vocals"] = ramp(p, 0.75 - beat / 4, 0.75)
    return a, b


def _double_drop(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Il nuovo brano sale sotto il vecchio, senza bassi né voce.
    b["gain"] = 0.9 * ramp(p, 0.0, 0.3) + 0.1 * ramp(p, 0.85, 1.0)
    b["eq_mid"] = 0.5 + 0.5 * ramp(p, 0.5 - beat / 4, 0.5)
    b["eq_bass"] = ramp(p, 0.5 - beat / 4, 0.5)
    b["vocals"] = ramp(p, 0.8, 0.85)

    # A metà arrivano insieme le due parti forti, con un basso solo.
    a["eq_bass"] = 1.0 - ramp(p, 0.5 - beat / 2, 0.5)
    a["gain"] = 1.0 - 0.15 * ramp(p, 0.5 - beat, 0.5) - 0.85 * ramp(
        p, 0.8, 1.0
    )

    if not plan.get("key_ok"):
        # Tonalità lontane: del vecchio brano restano batteria e voce.
        a["other"] = 1.0 - ramp(p, 0.5 - beat / 2, 0.5)
        b["other"] = ramp(p, 0.5 - beat / 4, 0.5)

    a["vocals"] = 1.0 - ramp(p, 0.8 - beat, 0.8)
    return a, b


def _call_response(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # I brani scorrono allineati e si passano la parola sulle battute.
    size = 1.0 / len(CALL_PATTERN)
    index = min(len(CALL_PATTERN) - 1, int(p / size + 1e-9))
    now = float(CALL_PATTERN[index] == "B")
    following = float(CALL_PATTERN[index + 1:index + 2] != "A")
    end = (index + 1) * size
    b["gain"] = now + (following - now) * ramp(p, end - beat / 8, end)
    a["gain"] = 1.0 - b["gain"]
    return a, b


def _dual_filter(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Il vecchio brano si assottiglia dal basso mentre il nuovo, prima
    # ovattato, si apre verso gli acuti. I bassi si scambiano a metà.
    a["filter"] = ("highpass", 0.9 * ramp(p, 0.0, 0.85))
    a["eq_bass"] = 1.0 - ramp(p, 0.5 - beat / 2, 0.5)
    a["gain"] = 1.0 - ramp(p, 0.65, 1.0)

    b["filter"] = ("lowpass", 0.8 * (1.0 - ramp(p, 0.15, 0.85)))
    b["eq_bass"] = ramp(p, 0.5 - beat / 4, 0.5)
    b["gain"] = ramp(p, 0.0, 0.25)
    return a, b


def _acapella_out(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Via la batteria, poi basso e strumenti: la voce resta sola per un
    # quarto della transizione e si spegne nell'echo quando entra il nuovo.
    a["drums"] = 1.0 - ramp(p, 0.125 - beat / 2, 0.125)
    a["bass"] = a["other"] = 1.0 - ramp(p, 0.25 - 2 * beat, 0.25)
    a["echo"] = 0.7 * ramp(p, 0.5 - 4 * beat, 0.5 - beat)
    a["gain"] = 1.0 - ramp(p, 0.5 - beat / 4, 0.5)

    if plan.get("smooth") == SMOOTH:
        b["gain"] = 0.4 + 0.6 * ramp(p, 0.5, 0.5 + 4 * beat)

    return a, b


def _cut(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    a["gain"] = 1.0 - ramp(p, 0.5 - beat / 16, 0.5)
    return a, b


def _reverb_out(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    if plan.get("smooth") == SMOOTH:
        a["reverb"] = 0.9 * ramp(p, 0.05, 0.4)
        a["filter"] = ("highpass", 0.4 * ramp(p, 0.2, 0.5 + 4 * beat))
        a["eq_bass"] = 1.0 - ramp(p, 0.5 - 2 * beat, 0.5 + beat)
        a["gain"] = 1.0 - ramp(p, 0.5 - 3 * beat, 0.5 + 4 * beat)
        return a, _soft_entry(p, beat)

    # Il suono diretto si allontana nel riverbero e si chiude sul beat; la
    # coda, senza bassi, copre l'ingresso del nuovo brano.
    a["reverb"] = 0.9 * ramp(p, 0.05, 0.4)
    a["filter"] = ("highpass", 0.55 * ramp(p, 0.1, 0.5))
    a["gain"] = 1.0 - 0.35 * ramp(p, 0.1, 0.45) - 0.65 * ramp(
        p, 0.5 - beat / 2, 0.5
    )
    b["gain"] = 0.55 + 0.45 * ramp(p, 0.5, 0.5 + 4 * beat)
    return a, b


def _spinback(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Negli ultimi due beat la mano ferma il disco e lo lancia indietro.
    x = (p - (0.5 - 2 * beat)) / (2 * beat)

    if x > 0.0:
        if x < 0.12:
            a["speed"] = 1.0 - x / 0.12
        else:
            spin = (min(x, 1.0) - 0.12) / 0.88
            a["speed"] = -4.0 * ramp(spin, 0.0, 0.25) * (1.0 - spin) ** 0.7

        a["gain"] = 1.0 - ramp(x, 0.7, 1.0)
        a["echo"] = 0.4 * ramp(x, 0.3, 0.7) * (1.0 - ramp(x, 0.9, 1.0))

    return a, b


def _gate(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Tagli da mezzo beat, poi da un quarto nell'ultima battuta.
    if p < 0.5:
        a["gate"] = (2 if p < 0.5 - 4 * beat - 1e-9 else 4,
                     ramp(p, 0.0, 0.25))

    a["filter"] = ("highpass", 0.55 * ramp(p, 0.1, 0.5))
    a["echo"] = 0.45 * ramp(p, 0.5 - 2 * beat, 0.5 - beat / 2)
    a["gain"] = 1.0 - ramp(p, 0.5 - beat / 8, 0.5)
    return a, b


def _riser(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Il brano si svuota mentre il rumore cresce e si schiarisce; mezzo
    # beat di respiro, poi il nuovo brano entra con la sua parte forte.
    end = 0.5 - beat / 2
    a["filter"] = ("highpass", 0.75 * ramp(p, 0.05, end))
    a["eq_bass"] = 1.0 - ramp(p, 0.25 - beat, 0.25)
    a["reverb"] = 0.5 * ramp(p, 0.25, end)
    a["gain"] = (1.0 - 0.3 * ramp(p, 0.2, end)) * (
        1.0 - ramp(p, end - beat / 8, end)
    )
    a["noise"] = 0.2 * min(1.0, p / end) ** 2 * (
        1.0 - ramp(p, end, 0.5)
    )
    a["sweep"] = min(1.0, p / end)
    return a, b


# Scratch, in beat: (inizio, durata, velocità media, cursore). Avanti e
# indietro si compensano, così la mano torna sempre sullo stesso suono.
# Cursore: 1 aperto, 0 chiuso, 2 o più: tagliuzzato in altrettante parti.
SCRATCH = (
    (0.0, 0.5, 1.0, 1), (0.5, 0.5, -1.0, 1),
    (1.0, 0.25, 1.3, 1), (1.25, 0.25, -1.3, 1),
    (1.5, 0.25, 1.3, 1), (1.75, 0.25, -1.3, 1),
    (2.0, 0.5, 1.1, 1), (2.5, 0.5, -1.1, 0),
    (3.0, 0.5, 1.1, 1), (3.5, 0.5, -1.1, 2),
    (4.0, 1.0, 0.8, 4), (5.0, 0.5, -1.6, 1),
    (5.5, 0.25, 1.3, 1), (5.75, 0.25, -1.3, 1),
    (6.0, 0.25, 1.5, 1), (6.25, 0.25, -1.5, 1),
    (6.5, 0.25, 1.5, 1), (6.75, 0.25, -1.5, 1),
    (7.0, 0.5, 1.2, 1), (7.5, 0.375, -1.6, 1)
)


def _scratch(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)

    # Il vecchio brano fa da base: senza voce e con meno medi.
    a["vocals"] = 1.0 - ramp(p, 0.0, beat)
    a["eq_mid"] = 1.0 - 0.45 * ramp(p, 0.0, beat)
    a["echo"] = 0.4 * ramp(p, 0.5 - 1.5 * beat, 0.5 - 0.5 * beat)
    a["gain"] = 1.0 - ramp(p, 0.5 - beat / 8, 0.5)

    if p > 0.5 + 1e-9:
        return a, b

    if plan.get("scratch_voice"):
        # Si graffia solo la voce: il suono classico dei dischi da scratch.
        b["drums"] = b["bass"] = b["other"] = 0.0

    b["speed"] = b["gain"] = 0.0
    now = p / beat

    for start, length, speed, fader in SCRATCH:
        x = (now - start) / length

        if 0.0 <= x < 1.0:
            # La mano accelera e rallenta: nessuno scatto alle inversioni.
            b["speed"] = speed * math.pi / 2 * math.sin(math.pi * x)

            if fader:
                part = x * fader % 1.0
                edge = 0.12 if fader == 1 else 0.2
                b["gain"] = plan.get("scratch_gain", 1.0) * min(
                    ramp(part, 0.0, edge),
                    1.0 - ramp(part, 0.85 - edge, 0.85) if fader > 1
                    else 1.0 - ramp(part, 1.0 - edge, 1.0)
                )
            break

    return a, b


def _on(now, at, width=0.06):
    """Interruttore: 0 prima di "at" (in beat), 1 da lì in poi."""
    return ramp(now, at - width, at)


def _gap(plan):
    """Beat di vuoto prima del drop, secondo il finale scelto."""
    return ENDINGS.get(plan.get("ending"), 1.0)


def tension(plan):
    """
    Da quanti beat prima del drop tacciono (batteria, basso). Rullata e
    stacco ne prendono il posto; negli altri finali si suona fino al vuoto.
    """
    kind = plan.get("ending", "roll")
    if kind == "roll":
        return 4.0, 4.0
    return (4.0 if kind == "fill" else _gap(plan)), _gap(plan)


def _thin(plan):
    """Quanto si assottiglia il suono prima del drop."""
    return 1.0 if plan.get("ending", "roll") == "roll" else 0.5


def _show_ending(a, b, now, drop, plan):
    """Nel vuoto prima del drop tacciono i deck: parla il campionatore."""
    gap = _gap(plan)
    a["gain"] *= 1.0 - _on(now, drop - gap)
    if gap:
        b["gain"] *= 1.0 - _on(now, drop - gap) + _on(now, drop)

    if now >= drop - 1e-6:
        b.update(NEUTRAL)
        a["gain"] = 0.0


def _mash_build(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    third = drop / 3

    # 1) Sotto il vecchio brano entrano i piatti del nuovo.
    b["filter"] = ("highpass", 0.75 * (1 - _on(now, third)))
    b["drums"] = 0.75 * ramp(now, third - 8, third - 5) + 0.25 * _on(
        now, third
    )
    # 2) Cambia la base: la voce vecchia canta su batteria e basso nuovi.
    a["drums"] = a["bass"] = 1 - _on(now, third)
    a["other"] = 1 - ramp(now, 2 * third - 4, 2 * third)
    b["bass"] = _on(now, third)
    b["other"] = ramp(now, 2 * third - 4, 2 * third)
    b["vocals"] = _on(now, drop)

    # 3) Tensione: via il basso, tutto si assottiglia, la voce va in eco.
    drums, bass = tension(plan)
    b["bass"] *= 1 - _on(now, drop - bass)
    b["drums"] *= 1 - 0.6 * _on(now, drop - drums)
    if now > 2 * third:
        b["filter"] = (
            "highpass", 0.65 * _thin(plan) * ramp(now, drop - 8, drop - 1)
        )
    a["vocals"] = 1 - _on(now, drop - 4)
    a["echo"] = 0.8 * ramp(now, drop - 8, drop - 5)
    # 4) Vuoto e drop.
    _show_ending(a, b, now, drop, plan)
    return a, b


def _drum_battle(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    third = drop / 3
    b["vocals"] = b["other"] = b["drums"] = b["bass"] = 0.0

    # Restano voce e ritmo del brano che esce.
    a["other"] = 1 - ramp(now, third / 2, third)

    if third <= now < 2 * third:
        # Una battuta ciascuno, poi mezza.
        size = 4 if now < 1.5 * third else 2
        turn = (now - third) % (2 * size) < size
        a["drums"] = a["bass"] = 1.0 - turn
        b["drums"] = b["bass"] = float(turn)
    elif now >= 2 * third:
        # Un beat ciascuno; il secondo lo rimonta il campionatore.
        turn = int(now // 2) % 2
        drums, bass = tension(plan)
        open_ = float(now % 2 < 1 and now < drop - drums)
        a["drums"], b["drums"] = open_ * (1 - turn), open_ * turn
        a["bass"] = 0.0
        # Un basso solo, senza interruzioni, tiene il passo.
        b["bass"] = 1 - _on(now, drop - bass)

    a["vocals"] = 1 - ramp(now, 2 * third - 1, 2 * third)
    a["echo"] = 0.7 * ramp(now, 2 * third - 4, 2 * third - 1) * (
        1 - _on(now, 2 * third + 1)
    )
    _show_ending(a, b, now, drop, plan)
    return a, b


def _fake_drop(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    fake = drop - 8

    a["filter"] = ("highpass", 0.7 * ramp(now, fake / 3, fake))
    a["bass"] = 1 - _on(now, fake - 8)
    a["vocals"] = 1 - ramp(now, fake - 9, fake - 8)
    a["drums"] = 1 - 0.5 * _on(now, fake - 4)
    a["echo"] = 0.8 * ramp(now, fake - 6, fake - 1)
    a["gain"] = 1 - _on(now, fake)

    # Tutti aspettano il drop: invece resta la voce nuova, da sola.
    b["drums"] = b["bass"] = b["other"] = 0.0
    b["vocals"] = float(bool(plan.get("voice_alone"))) * _on(now, fake)
    b["echo"] = 0.45 * ramp(now, drop - 4, drop - 2) * (
        1 - _on(now, drop - 0.5)
    )
    if now >= drop - 1e-6:
        b.update(NEUTRAL)
    elif now > drop - 0.06:
        for name in ("drums", "bass", "other"):
            b[name] = _on(now, drop)
    return a, b


def _vocal_loop(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    third = drop / 3

    # La voce passa al campionatore, che ne ripete una frase.
    a["vocals"] = 1 - _on(now, third)
    a["other"] = 1 - ramp(now, third, 1.5 * third)
    a["drums"] = a["bass"] = 1 - _on(now, 1.5 * third)

    b["vocals"] = 0.0
    b["drums"] = b["bass"] = _on(now, 1.5 * third)
    b["other"] = ramp(now, 1.5 * third, 2 * third)
    b["filter"] = (
        "lowpass", 0.75 * (1 - ramp(now, 1.5 * third, drop - 6))
    ) if now < drop - 5 else (
        "highpass", 0.6 * _thin(plan) * ramp(now, drop - 4, drop - 1)
    )
    b["bass"] *= 1 - _on(now, drop - tension(plan)[1])
    _show_ending(a, b, now, drop, plan)
    return a, b


def _vocal_tease(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    third = drop / 3

    # La voce vecchia si spegne in un'eco: le risponde quella nuova.
    a["echo"] = 0.7 * ramp(now, 0.0, 1.5) * (1 - _on(now, 3))
    a["vocals"] = 1 - ramp(now, 1.0, 2.0)
    a["drums"] = 1 - _on(now, 2 * third)
    a["bass"] = 1 - _on(now, 2 * third)
    a["other"] = 1 - ramp(now, 2 * third, drop - 6)
    a["filter"] = ("highpass", 0.6 * ramp(now, third, drop - 6))

    b["vocals"] = b["other"] = 0.0
    if plan.get("ending", "roll") != "roll":
        # Niente rullata: a riempire arrivano gli strumenti nuovi.
        b["other"] = ramp(now, drop - 7, drop - 5)
    b["drums"] = 0.6 * ramp(now, third, third + 4) + 0.4 * _on(
        now, 2 * third
    )
    b["filter"] = ("highpass", 0.7 * (1 - _on(now, 2 * third))) if (
        now < drop - 8
    ) else (
        "highpass", 0.6 * _thin(plan) * ramp(now, drop - 8, drop - 1)
    )
    b["bass"] = _on(now, 2 * third) * (
        1 - _on(now, drop - tension(plan)[1])
    )
    _show_ending(a, b, now, drop, plan)
    return a, b


def _chop_drop(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat

    a["echo"] = 0.7 * ramp(now, 1.0, 3.0) * (1 - _on(now, 4))
    a["vocals"] = 1 - ramp(now, 2.0, 4.0)
    rolling = plan.get("ending", "roll") == "roll"
    a["filter"] = (
        "highpass", 0.7 * _thin(plan) * ramp(now, drop / 3, drop - 1)
    )
    a["bass"] = 1 - _on(now, drop - (8 if rolling else _gap(plan)))
    a["drums"] = 1 - 0.5 * _on(now, drop - (8 if rolling else 4))
    if not plan.get("stems", True):
        # Senza stem il posto per il campionatore lo fanno i toni.
        a["eq_bass"] = a["bass"]
        a["eq_mid"] = 1 - 0.45 * ramp(now, 2.0, 4.0)
    a["gain"] = 1 - _on(now, drop - _gap(plan))
    return a, b


def _tempo_morph(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now = p / beat

    # Restano solo i colpi: da qui in poi li suona il campionatore.
    a["echo"] = 0.8 * ramp(now, 4.0, 7.0)
    a["bass"] = 1 - _on(now, 8)
    a["other"] = 1 - ramp(now, 3.0, 8.0)
    a["filter"] = ("highpass", 0.45 * ramp(now, 2.0, 8.0))
    a["gain"] = 1 - _on(now, 8)
    return a, b


def _rewind(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    a["vocals"] = 1 - _on(now, max(1.0, drop - 16))
    a["gain"] = 1 - _on(now, drop - 5)
    return a, b


def _voice_first(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now, drop = p / beat, 0.75 / beat
    third = drop / 3

    # 1) La voce vecchia finisce la frase e si perde in un'eco.
    a["vocals"] = 1 - ramp(now, third - 4, third - 1)
    a["echo"] = 0.6 * ramp(now, third - 7, third - 3) * (
        1 - _on(now, third)
    )
    # 2) Il nuovo cantante entra sulla base che si sta già ballando.
    b["vocals"] = _on(now, third)
    # 3) La nuova batteria prende il posto della vecchia, poi il resto.
    b["drums"] = _on(now, 2 * third)
    a["drums"] = 1 - _on(now, 2 * third)
    b["bass"] = b["other"] = 0.0
    a["bass"] = 1 - _on(now, drop - tension(plan)[1])
    a["other"] = 1 - ramp(now, 2 * third, drop - 2)
    a["filter"] = (
        "highpass", 0.5 * _thin(plan) * ramp(now, 2 * third, drop - 1)
    )
    _show_ending(a, b, now, drop, plan)
    return a, b


def _genre_bridge(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now = p / beat

    # La batteria la suona già il campionatore: qui si toglie la vecchia e
    # il resto del brano si allontana.
    a["drums"] = 1 - _on(now, 4)
    a["bass"] = 1 - _on(now, 8)
    a["vocals"] = 1 - ramp(now, 6, 8)
    a["other"] = 1 - ramp(now, 6, 12)
    a["filter"] = ("highpass", 0.5 * ramp(now, 6, 12))
    a["echo"] = 0.6 * ramp(now, 5, 7.5)
    a["gain"] = 1 - ramp(now, 11, 12)
    return a, b


def _suspend(p, beat, plan):
    a, b = dict(NEUTRAL), dict(NEUTRAL)
    now = p / beat

    # Via il ritmo, poi tutto si scioglie nelle note tenute.
    a["bass"] = 1 - ramp(now, 3, 4)
    a["drums"] = 1 - ramp(now, 3, 4)
    a["eq_bass"] = a["bass"]
    a["reverb"] = 0.7 * ramp(now, 1, 4)
    a["filter"] = ("highpass", 0.35 * ramp(now, 3, 8))
    a["gain"] = 1 - ramp(now, 4, 8)
    b["gain"] = 0.7 + 0.3 * ramp(p, 0.75, 0.75 + 4 * beat)
    return a, b


def _key_ride(p, _beat, plan):
    # L'intonazione la corregge il motore: con le armonie compatibili si
    # può usare una sovrapposizione vera.
    return automate(
        dict(plan, style=plan["blend"], extras=(), key_ok=True), p
    )


def _tempo_ride(p, _beat, plan):
    # Prima metà: il brano uscente suona da solo mentre il motore ne sposta
    # il tempo. Seconda metà: una sovrapposizione normale.
    return automate(
        dict(plan, style=plan["blend"], bars=plan["bars"] / 2),
        max(0.0, 2.0 * p - 1.0)
    )


_CURVES = {
    "stem_swap": _stem_swap,
    "bass_swap": _bass_swap,
    "filter": _filter,
    "echo_out": _echo_out,
    "drop": _drop,
    "brake": _brake,
    "crossfade": _crossfade,
    "drum_swap": _drum_swap,
    "double_drop": _double_drop,
    "call_response": _call_response,
    "dual_filter": _dual_filter,
    "acapella_out": _acapella_out,
    "cut": _cut,
    "reverb_out": _reverb_out,
    "spinback": _spinback,
    "gate": _gate,
    "riser": _riser,
    "tempo_ride": _tempo_ride,
    "key_ride": _key_ride,
    "scratch": _scratch,
    "mash_build": _mash_build,
    "drum_battle": _drum_battle,
    "fake_drop": _fake_drop,
    "vocal_loop": _vocal_loop,
    "vocal_tease": _vocal_tease,
    "chop_drop": _chop_drop,
    "tempo_morph": _tempo_morph,
    "rewind": _rewind,
    "voice_first": _voice_first,
    "genre_bridge": _genre_bridge,
    "suspend": _suspend
}


class TempoRide:
    """
    Cambio graduale di tempo: nella prima metà della transizione il brano
    uscente passa dal suo tempo a quello d'incontro (a metà strada, in
    proporzione, dal tempo del brano entrante), poi il tempo resta fermo.
    """

    def __init__(self, bars, start_bpm, target_bpm):
        self.start = start_bpm
        self.meeting = (start_bpm * target_bpm) ** 0.5
        self.beats = 4.0 * bars
        # Durata della rampa: media esatta fra i due tempi.
        self.ramp = 60.0 * self.beats / (self.start + self.meeting)
        self.duration = self.ramp + 30.0 * self.beats / self.meeting

    def beats_at(self, seconds):
        """Beat trascorsi dall'inizio della transizione."""
        if seconds >= self.ramp:
            return self.beats / 2.0 + (
                (seconds - self.ramp) * self.meeting / 60.0
            )

        x = max(0.0, seconds) / self.ramp
        eased = x ** 3 - x ** 4 / 2.0
        return (
            self.start * seconds
            + (self.meeting - self.start) * self.ramp * eased
        ) / 60.0


_LEVELS = [
    key for key, value in NEUTRAL.items()
    if isinstance(value, float) and key not in ("speed", "noise", "sweep")
]


def _average(states):
    """Media di più istanti: trasforma uno scambio secco in graduale."""
    result = dict(states[len(states) // 2])

    for key in _LEVELS:
        result[key] = sum(state[key] for state in states) / len(states)

    filters = [state["filter"] for state in states if state["filter"]]

    if filters:
        result["filter"] = (
            filters[0][0],
            sum(amount for _, amount in filters) / len(states)
        )

    return result


def _add_extras(outgoing, p, beat, plan):
    """Effetti richiesti in più: crescono finché il brano esce di scena."""
    end = 0.5 if plan["style"] in INCOMING_AT else 0.75
    amount = ramp(p, 0.1, end)

    for extra in plan["extras"]:
        if extra in ("echo", "reverb"):
            outgoing[extra] = max(outgoing[extra], 0.6 * amount)
        elif extra == "filter" and not outgoing["filter"]:
            outgoing["filter"] = ("highpass", 0.6 * amount)
        elif extra == "noise" and not outgoing["noise"]:
            outgoing["noise"] = 0.12 * amount ** 2 * (
                1.0 - ramp(p, end, end + 2 * beat)
            )
            outgoing["sweep"] = amount


def automate(plan, progress):
    """Stato (uscente, entrante) al progresso indicato."""
    style = plan["style"]
    beat = 1.0 / (4.0 * plan["bars"])
    curve = _CURVES[style]

    if style == "tempo_ride":
        # La sovrapposizione finale applica da sé carattere ed effetti.
        return curve(progress, beat, plan)

    width = 0.0

    if plan.get("smooth") == SMOOTH:
        width = SMOOTH_BEATS.get(style, 0) * beat / 2

        if not plan.get("key_ok"):
            width /= 2

    # Ai due estremi la finestra si chiude: inizio e fine restano esatti.
    width = min(width, progress, 1.0 - progress)

    if width > 0.0:
        pairs = [
            curve(progress + width * step / 4, beat, plan)
            for step in range(-4, 5)
        ]
        outgoing = _average([pair[0] for pair in pairs])
        incoming = _average([pair[1] for pair in pairs])
    else:
        outgoing, incoming = curve(progress, beat, plan)

    if plan.get("extras"):
        _add_extras(outgoing, progress, beat, plan)

    return outgoing, incoming
