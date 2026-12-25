"""
Comprensione delle richieste scritte in chat.

La chat traduce il testo in una lista di azioni; è l'interfaccia ad
eseguirle e a rispondere con ciò che è successo davvero. Funziona tutto in
locale, senza servizi esterni.

respond(messaggio, libreria) -> lista di:
  ("do", azione, parametri)  richiesta da eseguire
  ("say", testo)             risposta definitiva
  ("talk", testo)            conversazione: se è collegato un modello AI
                             (ai_brain.py) risponde lui, altrimenti testo
"""

import random
import re
import unicodedata
from difflib import SequenceMatcher, get_close_matches

from chat_orders import OrderPhrases
from transitions import (
    BLENDS, DEFAULT_STYLES, STYLE_HINTS, STYLES
)


HELP = (
    "Scrivimi normalmente, anche più cose insieme. Per esempio:\n"
    "• Musica: «metti Money Trees», «qualcosa di Kendrick», «poi metti "
    "SexyBack», «prossima», «pausa»\n"
    "• Atmosfera: «qualcosa di più tranquillo», «energia 80», «resta sui "
    "125 bpm», «serata che cresce», «energia costante»\n"
    "• Transizioni: «prossima transizione con echo out», «cambia adesso "
    "con un drop», «mixa più spesso», «scegli tu le transizioni». "
    "Tecniche: stem, blend, filtro, filtro doppio, echo, drop, drop doppio, "
    "brake, dissolvenza, cambio di batteria, acapella, botta e risposta, "
    "taglio secco, riverbero, spinback, gate, salita con rumore, cambio "
    "graduale di tempo, cambio di tonalità, scratch, finto drop, sfida di "
    "batterie, voce in loop, voce tagliuzzata, assaggio del ritornello, "
    "tensione e drop, rewind, voce nuova sulla vecchia base, ponte di ritmo, "
    "sospensione. «non usare il taglio secco nelle transizioni» lo "
    "toglie "
    "dalle scelte\n"
    "• Fantasia: «più creativo», «transizioni da spettacolo», «transizioni "
    "pulite»\n"
    "• Transizioni su misura: «transizioni più morbide», «prossima "
    "transizione lunga con riverbero e filtro», «transizione di 32 "
    "battute», «usa solo riverbero, blend e filtro nelle transizioni», "
    "«nella prossima transizione fai entrare prima la batteria, poi il "
    "basso e infine la voce»\n"
    "• Playlist: «crea una playlist Festa», «aggiungi Alright alla playlist "
    "Festa», «suona la playlist Festa», «dopo passa alla playlist Relax», "
    "«quando finisce la playlist passa a Relax», «torna a tutta la "
    "libreria»\n"
    "• Remix: «mashup tra Alright e SexyBack», «voce di Alright sulla base "
    "di SexyBack», «remix continuo»\n"
    "• Più avanti: «dopo la transizione con Zombie fai un mashup tra "
    "Alright e SexyBack», «quando parte Money Trees alza i bassi», «alle "
    "23:30 metti Zombie», «ogni 5 transizioni fai uno scratch», «che ordini "
    "hai in programma?»\n"
    "• Memoria: «ricorda che…», «non mi piace…», «cosa ti ricordi?», «bella "
    "questa transizione»\n"
    "• Scaletta e prove: «prepara una scaletta in crescendo», «fammi sentire "
    "il passaggio tra Alright e SexyBack», «provane un'altra», «tieni "
    "questa»\n"
    "• Stem: «togli la voce», «solo batteria», «basso al 60», «rimettila»\n"
    "• Suono: «meno bassi», «filtro», «togli l'echo», «volume a metà», "
    "«loop di 4 battute», «più veloce»\n"
    "• Domande: «cosa sta suonando?», «cosa metti dopo e perché?», «quanto "
    "manca?», «che brani hai?»"
)

ON = "metti attiva accendi aggiungi inserisci voglio dammi usa vai avvia fai"
BACK = "rimetti rimettere riattivare riattiva ripristina riaccendi riporta torna rimettilo rimettila rimettili riattivala riattivalo"
OFF = "togli togliere spegnere levare leva disattiva spegni rimuovi silenzia muta elimina senza basta stop ferma toglilo toglila toglili levalo levala disattivalo disattivala spegnilo spegnila mute"
UP = "alza alzare alzarla aumenta aumentare piu su pompa spingi alzalo alzala alzali aumentalo aumentala"
DOWN = "abbassa abbassare ridurre riduci diminuisci meno giu cala abbassalo abbassala abbassali riducilo riducila"

STEMS = {
    "vocals": "voce voci vocal vocals cantato acapella acappella",
    "drums": "batteria drum drums percussioni",
    "bass": "basso bass",
    "other": "strumenti strumentale strumentali melodia strumento"
}

STYLE_WORDS = (
    ("voice_first", r"\bvoce nuova sulla (vecchia )?base|"
                    r"\bnuov[ao] (cantante|voce) (prima|sulla|sopra)"),
    ("genre_bridge", r"\bponte (di ritmo|ritmico|(tra|fra) (i )?generi)|"
                     r"\bcambio di genere"),
    ("suspend", r"\bsospension\w*|\bsospes[aeio]\b|\bnote ferme"),
    ("fake_drop", r"\bfint[oi] drop|\bdrop fint[oi]|\bfake drop"),
    ("drum_battle", r"\b(sfida|battaglia) (di |delle |tra le )?batteri\w*|"
                    r"\bdrum battle"),
    ("chop_drop", r"\bvoc[ei] (tagliuzzat|spezzettat|a pezzetti)\w*|"
                  r"\bchop\w*"),
    ("vocal_loop", r"\bvoce in loop|\bloop (di |della |con la )?voce|"
                   r"\bvocal loop"),
    ("vocal_tease", r"\bassaggi\w*( del ritornello| della voce)?|"
                    r"\banticip\w* (il ritornello|la voce)|\bteas\w*"),
    ("mash_build", r"\bmashup (poi |con |e )?(tensione|drop)|"
                   r"\btensione( e drop)?\b"),
    ("tempo_morph", r"\bbatteria che (cambia tempo|accelera|rallenta)|"
                    r"\bmorph\w*"),
    ("rewind", r"\brewind|\briavvolg\w*"),
    ("key_ride", r"\b(cambi\w*|passaggio) (graduale )?(di |la |della )?"
                 r"(tonalita|intonazione)\b|\bkey (ride|change|shift)|"
                 r"\bintonat\w*|\bintona\b|\bstessa tonalita\b|"
                 r"\btonalita\b"),
    ("scratch", r"\bscra(tch|c)\w*|\bgraffi\w*"),
    ("tempo_ride", r"\b(cambio|passaggio|transizione) (graduale|di tempo)|"
                   r"\btempo graduale|\bgradual\w* .*\btempo\b|"
                   r"\btempo .*\bgradual\w*|\btempo ride"),
    # Prima i nomi composti: "drop doppio" non è un semplice "drop".
    ("double_drop", r"\bdouble drop|\bdrop doppio|\bdoppio drop"),
    ("dual_filter", r"\bfiltro doppio|\bdoppio filtro|\bdual filter"),
    ("call_response", r"\bbotta e risposta|\bcall and response|\balterna\w*"),
    ("acapella_out", r"\bacapella|\ba cappella|\bsolo (la )?voce"),
    ("drum_swap", r"\bcambio (di |della )?batteri\w*|\bdrum swap|"
                  r"\btransizion\w* .*\bbatteri\w*"),
    ("cut", r"\btaglio( secco| netto)?\b|\bcut\b|\b(cambio|stacco) (secco|netto)\b"),
    ("reverb_out", r"\briverber\w*|\breverb"),
    ("spinback", r"\bspinback|\bbackspin|\bindietro\b"),
    ("gate", r"\bgate\b|\bspezzett\w*"),
    ("riser", r"\briser\b|\brumore\b|\bfruscio\b|\bsalita\b|\bwhoosh\b"),
    ("echo_out", r"\becho|\beco\b"),
    ("drop", r"\bdrop|loop roll|\broll\b"),
    ("brake", r"\bbrake|\bfrenat|\bfreno"),
    ("filter", r"\bfiltr|\bfilter"),
    ("stem_swap", r"\bstem"),
    ("bass_swap", r"\bbass swap|\bbassi\b|\bblend"),
    ("crossfade", r"\bcrossfade|dissolvenz|\bsfum")
)

# Tecniche che si possono aggiungere a un'altra come effetto.
AS_EXTRA = {
    "echo_out": "echo", "reverb_out": "reverb", "filter": "filter",
    "dual_filter": "filter", "riser": "noise"
}
SOFT = (
    r"\b(morbid\w*|dolc[ei]\w*|delicat\w*|fluid\w*|natural\w*|lisc\w*|"
    r"soft|armonios\w*|graduali|invisibil\w*|impercettibil\w*|"
    r"(nessuno|non) se ne accorg\w*|non si (sent|not)\w*|"
    r"non si dev\w* (sent|not)\w*)\b"
)
HARD = (
    r"\b(brusc\w*|energic\w*|aggressiv\w*|secc[aohei]\w*|decis\w*|"
    r"esplosiv\w*|si (sent|not)ono troppo|nett[aoie]\b|movimentat\w*)"
)
PLAYLIST = r"\b(playlist|scalett\w+|sottocartell\w+|cartell\w+)\b"

MOODS = (
    (0.95, "scatenat scatena pogo devast a palla spacca massima energia"),
    (0.85, "energic energetic carico carica festa ballare ballabile movimentat potente gasat hype allegr"),
    (0.5, "normale intermedi via di mezzo"),
    (0.2, "tranquill rilassa rilassant calmo calma chill soft lento lenta romantic relax aperitivo cena sottofondo")
)

NUMBER_WORDS = {
    "zero": 0, "uno": 1, "una": 1, "due": 2, "quattro": 4, "otto": 8,
    "dieci": 10, "venti": 20, "trenta": 30, "quaranta": 40,
    "cinquanta": 50, "sessanta": 60, "settanta": 70, "ottanta": 80,
    "novanta": 90, "cento": 100, "meta": 50, "massimo": 100, "max": 100
}

STOPWORDS = set(
    "il lo la i gli le l un una uno di a da in con su per tra fra e o che "
    "the and of i me my you to is it feat ft official video audio music "
    "visualizer version album lyrics remix hd".split()
)

# Parole note, per correggere gli errori di battitura.
VOCABULARY = sorted(set(
    " ".join([ON, BACK, OFF, UP, DOWN, *STEMS.values()]).split()
) | set(
    "volume prossima prossimo canzone brano brani transizione transizioni "
    "scratch rewind tensione finto sfida assaggio creativo creative fantasia spettacolo serata cresce crescendo costante graduale gradualmente riverbero spinback spezzettato rumore salita acapella doppio taglio secco netto botta risposta alternati alternando "
    "mashup remix energia tranquillo filtro echo bassi medi alti pausa "
    "riprendi suonando perche coda libreria analizza separa battute aiuto "
    "cambia veloce lento ritornello energico automatico continuo mixa "
    "morbida morbide morbido lunga lunghe corta corte battute secondi "
    "playlist cartella sottocartella "
    "spesso adesso subito tonalita musica festa".split()
))


def normalise(text):
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9:%#]+", " ", text)
    return " ".join(text.split())


def short_title(title):
    """Titolo senza le aggiunte tra parentesi in fondo."""
    short = re.sub(r"(\s*[(\[][^()\[\]]*[)\]])+\s*$", "", title).strip()
    return short if len(short) >= 3 else title


def clean_title(track):
    title = re.sub(r"[\(\[].*?[\)\]]", " ", str(track.get("title", "")))
    artist = normalise(track.get("artist", ""))

    # "Artista - Titolo": tiene solo il titolo.
    if " - " in title:
        head, tail = title.split(" - ", 1)
        if not artist or artist == "sconosciuto" or (
            normalise(head) in artist or artist in normalise(head)
        ):
            title = tail

    return " ".join(normalise(title).split())


def title_parts(track):
    """
    ("artista", "titolo") letti dal nome "Artista - Titolo", tipico dei
    brani in cui l'artista indicato nel file è un altro.
    """
    title = re.sub(r"[\(\[].*?[\)\]]", " ", str(track.get("title", "")))
    head, dash, tail = title.partition(" - ")
    return (normalise(head), normalise(tail)) if dash else ("", "")


def similar(a, b):
    return SequenceMatcher(None, a, b).ratio()


# Parole con cui si chiede un dato semplice ("che brano suona ora?"): se ce
# ne sono altre la domanda è più complessa e tocca al modello.
PLAIN_INFO = set(
    "cosa che cos c chi e il la lo i le gli un una di del della nella in al "
    "alla sta stai suona suonando suoni suonera canzone canzoni brano brani "
    "titolo questo questa quale qual quali hai ho prossimo prossima dopo "
    "metti metterai viene quanto quanti quante manca finisce fine coda bpm "
    "tonalita canta ora adesso si chiama tutti tutte libreria transizione "
    "fai farai elenco lista mostrami dimmi scaletta".split()
)
ASKING = (
    r"^(e |ma |allora |scusa |senti )?(cosa|cos|che (?!bel|gran|brutt|schif)|"
    r"chi|come|quanto|quanti|quante|quale|qual|quali|perche|dove|sai|"
    r"conosci|pensi|credi|ti piace|e vero)\b|\bsecondo te\b|"
    r"\bperche\b|\bche differenza\b|\bche ne (pensi|dici)\b"
)
# "Puoi mettere...?" è una richiesta, anche con il punto di domanda.
POLITE = (
    r"^(e |ma |allora |dai |senti |scusa )*(mi )?(puoi|potresti|riesci a|"
    r"metti\w*|suona\w*|fai|fammi|alza|abbassa|togli|cambi|cambia|passi|"
    r"fermi|quando (parte|arriva|finisce|entra))\b"
)
# Chiedono un parere: il modello propone, l'utente decide.
ADVICE = (
    r"\bconsigl\w*|\bpropo\w*|\bsugger\w*|\bsecondo te\b|\bche ne \w+|"
    r"\bquale\b.*\bmeglio\b|\bperche\b|\bche differenza\b|\bti piace\b"
)


class AIChat(OrderPhrases):

    # Azioni lunghe o drastiche: mai per iniziativa del modello AI.
    USER_ONLY = (
        "stop", "analyze", "separate", "clear_queue", "info", "forget",
        "vote", "trial", "trial_next", "trial_keep", "trial_stop"
    )

    def __init__(self, smart_dj=None):
        # Playlist dell'utente: (id, nome).
        self.playlists = []
        self.smart_dj = smart_dj
        self.history = []
        self.library = []
        # Ultimo oggetto nominato: serve per "toglilo", "di più", "ancora".
        self.last = None
        # Interpretazione incerta: se c'è il modello AI decide lui.
        self.uncertain = False
        # Vero mentre si legge l'azione contenuta in un ordine.
        self._nested = False
        # Saluti e opinioni: il modello AI risponde ma non agisce.
        self.only_talk = False
        # Il messaggio è una domanda, non un comando.
        self.question = False
        # Le regole bastano: comando breve e chiaro, o dato semplice.
        self.sure = True

    def respond(self, message, library=(), playlists=()):
        self.library = list(library)
        self.playlists = list(playlists)
        self.history.append({"role": "user", "message": message})
        self.uncertain = False
        self.only_talk = False
        actions = self._understand(message)
        text = normalise(message)
        # Le frasi brevi ("più energia", "ancora") sono comandi chiari.
        self.uncertain = self.uncertain and len(text.split()) >= 5
        self.question = not re.search(POLITE, text) and (
            "?" in message or re.search(ASKING, text) is not None
        )
        self.sure = self._is_sure(text, actions)

        if re.search(ADVICE, text) and not re.search(
            r"\b(metti\w*|suona\w*|fai|fammi|passa|crea)\b", text
        ):
            self.only_talk = True
        elif len(text.split()) > 3 and re.match(r"no\b", text):
            # "No, qualcosa di più..." corregge la proposta di prima.
            self.only_talk = False
        self.history = self.history[-40:]
        return actions

    # Ordini con una loro grammatica: se riconosciuti si eseguono, anche
    # quando la frase è lunga.
    EXACT = (
        "order", "setlist", "setlist_start", "setlist_off", "setlist_save",
        "pick", "bridge", "transition", "style", "allow_style", "creative",
        "evening",
        "remember", "forget", "taste", "vote", "trial", "updates",
        "genres"
    )

    def _is_sure(self, text, actions):
        """
        Le regole cercano parole chiave: vanno bene per i comandi brevi, ma
        in una frase lunga o in una domanda prendono fischi per fiaschi.
        """
        if self.uncertain or any(a[0] == "talk" for a in actions):
            return False

        words = text.split()

        if all(a[0] == "say" for a in actions):
            return len(words) <= 5 or actions[0][1] == HELP
        if not self.question and any(a[1] == "info" for a in actions):
            return all(word in PLAIN_INFO for word in words)

        # "Quella", "l'altra": serve sapere di cosa si parlava.
        if re.search(r"\bquell[aoe]\b|\bl altr[ao]\b", text):
            return False

        if self.question:
            if all(a[1] in ("updates", "trial", "vote") for a in actions):
                return True
            return all(
                a[0] == "do" and a[1] == "info" and a[2]["topic"] != "why"
                for a in actions
            ) and all(word in PLAIN_INFO for word in words)

        names = [a[1] for a in actions if a[0] == "do"]

        if all(
            name in self.EXACT or name.startswith("playlist")
            for name in names
        ):
            return True

        # I titoli e gli artisti non rendono difficile una frase.
        known = set()

        for track in self.library:
            known.update(normalise(
                f"{track['title']} {track['artist']}"
            ).split())

        rest = [w for w in words if w not in known or w in STOPWORDS]
        return len(rest) <= 4 + 3 * len(names)

    def commands_from_ai(self, phrases, reply=""):
        """
        Traduce i comandi proposti dal modello AI. Quelli non riconosciuti
        o che l'utente deve chiedere di persona vengono scartati.
        """
        actions = []
        saved = self.last

        for phrase in phrases:
            phrase = self._fill_title(phrase, reply)

            if phrase is None:
                continue

            # Aggettivi che le regole non conoscono.
            phrase = re.sub(
                r"\b(epic[ao]|esplosiv[ao]|spettacolare|potente|pazzesc[ao])\b",
                "energica", phrase, flags=re.IGNORECASE
            )
            phrase = re.sub(
                r"(transizion[ei]) (energic\w)\b", r"\1 con carattere energico",
                phrase, flags=re.IGNORECASE
            )
            exact = self._exact_song(phrase)

            if exact:
                actions += [a for a in exact if a not in actions]
                continue

            phrase = self._plain_titles(phrase)
            understood = self._understand(phrase)

            if re.match(
                r"\s*(dopo (la|il|\d)|quando|appena|ogni \d|alle \d|tra \d)",
                phrase, re.IGNORECASE
            ) and not any(
                a[1] in ("order", "playlist_play") for a in understood
            ):
                # Un ordine per dopo capito a metà non va eseguito adesso.
                continue

            if "transizion" in phrase.lower():
                # Transizione non capita: non è la richiesta di cambiare
                # brano.
                understood = [
                    a for a in understood if a[1] != "next" and not any(
                        name == "next" for name, _ in a[2].get("then", ())
                    )
                ]

            actions += [
                a for a in understood
                if a[0] == "do" and a[1] not in self.USER_ONLY
                and a not in actions and not any(
                    name in self.USER_ONLY for name, _ in a[2].get("then", ())
                )
            ]

        if not actions:
            self.last = saved

        # Due "metti" di fila: il secondo non deve tagliare il primo.
        started = False

        for index, action in enumerate(actions):
            if action[1] == "play_track":
                if started:
                    actions[index] = ("do", "queue_track", {
                        "track_id": action[2]["track_id"]
                    })
                started = True

        return actions

    def _fill_title(self, phrase, reply):
        """
        A volte il modello copia "TITOLO" dagli esempi: il titolo vero è
        nella sua risposta, o in ciò che aveva appena proposto.
        """
        if not re.search(r"\bTITOLO\d?\b", phrase):
            return phrase

        texts = [reply] + [
            item["message"] for item in self.history[:-1][:-4:-1]
            if item["role"] == "assistant"
        ]

        for text in texts:
            text = f" {normalise(text)} "
            named = [
                (text.find(f" {name} "), short_title(track["title"]))
                for track in self.library
                for name in (
                    normalise(short_title(track["title"])),
                    title_parts(track)[1]
                ) if len(name) >= 4 and f" {name} " in text
            ]
            if named:
                title = min(named)[1]
                return re.sub(r"\bTITOLO\d?\b", lambda _: title, phrase)
        return None

    def _exact_song(self, phrase):
        """"metti TITOLO" con il titolo copiato dall'elenco, virgole incluse."""
        found = re.fullmatch(
            r"\s*(poi )?(?:metti|suona)(?: in coda)? (.+?)\s*(\(in coda\))?\s*",
            phrase, flags=re.IGNORECASE
        )

        if not found:
            return None

        name = normalise(found.group(2))
        track = next((
            t for t in self.library
            if name in (normalise(t["title"]), normalise(
                short_title(t["title"])
            ))
        ), None)

        if not track:
            return None
        return [("do", (
            "queue_track" if found.group(1) or found.group(3)
            else "play_track"
        ), {"track_id": track["id"]})]

    def _plain_titles(self, phrase):
        """
        Il modello copia i titoli interi: "(feat. X)" e "[Official Video]"
        sembrerebbero altri brani o frasi separate.
        """
        for track in sorted(
            self.library, key=lambda t: -len(t["title"])
        ):
            title = track["title"]
            short = short_title(title)

            if short != title and title.lower() in phrase.lower():
                phrase = re.sub(
                    re.escape(title), lambda _: short, phrase,
                    flags=re.IGNORECASE
                )
        return phrase

    def remember_reply(self, text):
        self.history.append({"role": "assistant", "message": text})

    def clear_history(self):
        self.history.clear()
        self.last = None

    # ==================================================
    # FRASI
    # ==================================================

    def _understand(self, message):
        if not self._nested:
            special = self._parse_special(message, normalise(message))
            if special:
                return special

        # "I cambi", "il prossimo cambio": sono le transizioni, non la
        # richiesta di cambiare brano.
        message = re.sub(
            r"\b(i|nei|dei|ai|questi|prossimi) cambi\b(?! d)", r"\1 transizioni",
            message, flags=re.IGNORECASE
        )
        message = re.sub(
            r"\bprossimo cambio\b(?! (d|grad|secc|nett|batt))",
            "prossima transizione", message, flags=re.IGNORECASE
        )
        # "...quando cambi canzone", ma non la domanda "quando cambi?".
        message = re.sub(
            r"(?<=\w)\s+quando (cambi|passi|mixi)\b"
            r"( (da una )?(brano|canzone|pezzo|traccia))?( all altra)?",
            " nelle transizioni", message, flags=re.IGNORECASE
        )
        if re.search(r"\btransizion", message, re.IGNORECASE):
            message = re.sub(
                r"\bfal(lo|la|le|li)\b", " ", message, flags=re.IGNORECASE
            )
        text = normalise(message)

        if not text:
            return [("say", "Scrivimi qualcosa!")]

        # Un titolo può contenere "e" o virgole: prima la frase intera.
        if re.search(r"\b(mashup|remix|base)\b", text):
            whole = self._parse(text)
            if whole and whole[0][1] in ("mashup", "auto_mashup"):
                return whole

        # Descrizioni che contengono "e", "poi" e virgole: frase intera.
        whole = self._parse_playlist(message, editing=True)

        if whole:
            return whole

        if not re.search(PLAYLIST, text) and not self._named(text):
            whole = self._parse_transition(self._fix_typos(text))
            if whole:
                return whole

        actions = []

        for clause in re.split(
            r"[,;.!?\n]+|\be poi\b|\bpoi\b(?=\s+\w+\s)", message.lower()
        ):
            clause_text = normalise(clause)

            if clause_text:
                actions += self._parse_joined(clause_text)

        # "poi metti X" significa in coda, non subito.
        if re.search(r"\bpoi\b", text) and not re.search(
            r"\b(adesso|ora|subito)\b", text
        ):
            tracks = [a for a in actions if a[:2] == ("do", "play_track")]
            if tracks:
                last = tracks[-1]
                last_index = max(
                    i for i, a in enumerate(actions) if a is last
                )
                actions[last_index] = ("do", "queue_track", {
                    "track_id": last[2]["track_id"]
                })
            actions = [
                ("do", "playlist_play", dict(a[2], when="next"))
                if a[:2] == ("do", "playlist_play") and a[2]["when"] == "now"
                else a for a in actions
            ]

        understood = [a for a in actions if a[0] != "unknown"]

        if understood:
            # I convenevoli non servono se c'è una richiesta vera.
            if any(a[0] == "do" for a in understood):
                understood = [a for a in understood if a[0] == "do"]
                topics = [a[2].get("topic") for a in understood]
                # "cosa metti dopo e perché": è una domanda sola.
                if "why" in topics and len(set(topics)) > 1:
                    understood = [
                        a for a in understood if a[2].get("topic") != "why"
                    ]
                return [
                    a for i, a in enumerate(understood)
                    if a not in understood[:i]
                ]
            return understood[:1]

        return [("talk", self._fallback(text))]

    # ==================================================
    # PLAYLIST
    # ==================================================

    def _named(self, text):
        """Vero se la frase cita un brano, senza segnarla come incerta."""
        uncertain = self.uncertain
        found = self._find_tracks(text)
        self.uncertain = uncertain
        return bool(found)

    def _find_playlists(self, text):
        """Playlist citate: [(id, nome normalizzato)] in ordine."""
        found = []

        for key, name in sorted(
            self.playlists, key=lambda item: -len(item[1])
        ):
            clean = normalise(name)
            match = clean and re.search(rf"\b{re.escape(clean)}\b", text)

            if match:
                found.append((match.start(), key, clean))
                # Un nome dentro un altro ("Rap" in "Rap italiano").
                text = (
                    text[:match.start()] + "\0" * len(clean)
                    + text[match.end():]
                )

        if not found:
            # Nome scritto con un errore, subito dopo "playlist".
            match = re.search(PLAYLIST + r"\s+(.+)", text)
            for key, name in self.playlists:
                clean = normalise(name)
                size = len(clean.split())
                if match and similar(
                    " ".join(match.group(2).split()[:size]), clean
                ) >= 0.8:
                    return [(key, clean)]

        return [(key, clean) for _, key, clean in sorted(found)]

    def _parse_playlist(self, message, editing=False):
        """
        Richieste sulle playlist. "editing": solo creazione e modifica, che
        si leggono dalla frase intera perché possono elencare più brani.
        """
        text = normalise(message)
        has = lambda pattern: re.search(pattern, text) is not None
        do = lambda action, **params: [("do", action, params)]
        mention = has(PLAYLIST)

        if not editing and has(
            r"\b(tutta la libreria|tutti i brani|tutte le canzoni)\b"
        ) and not has(r"\b(analizza|separa|che|quanti|quante|quali)\b") and (
            has(r"\b(torna|usa|suona|scegli|passa|prendi|metti)\b")
        ):
            return do("playlist_play", playlist=None, when=(
                "next" if has(r"\bdopo\b|\bprossim") else "now"
            ))

        found = self._find_playlists(text)

        if not mention and not (
            found and has(r"\bpassa\b|\btransizion\w*|\bpassaggio\b")
        ):
            return None

        rest = text

        for _, clean in found:
            rest = re.sub(rf"\b{re.escape(clean)}\b", " ", rest)

        rest = re.sub(PLAYLIST, " ", rest)
        uncertain = self.uncertain
        ids = [t["id"] for t in self._find_tracks(rest)] or [
            t["id"] for t in self._find_artist(rest)
        ]
        self.uncertain = uncertain
        this = has(r"\bquest[ao]\b|\battuale\b|\bche (sta )?suona\w*")

        # ---- creare ----
        if mention and has(
            r"^(per favore )?(crea\w*|nuova|fammi|fai|aggiungi (una )?nuova)\b"
        ) and (has(r"\b(crea\w*|nuova)\b") or not found):
            if not editing:
                return None

            name, inside = self._playlist_name(message)

            if not name:
                return [("say", "Come la chiamo? Per esempio «crea una "
                                "playlist Festa».")]

            parent = next(
                (
                    key for key, item in self.playlists
                    if inside and normalise(item) == normalise(inside)
                ), None
            )
            # I brani sono quelli dopo "con", non nel nome.
            rest = re.split(r"\bcon\b", text, maxsplit=1)[-1]

            if re.match(r"(di|per) ", name, re.IGNORECASE):
                # "Una playlist di roba tranquilla": i brani adatti li può
                # scegliere il modello AI, se c'è.
                name = name.split(" ", 1)[1]
                name = name[:1].upper() + name[1:]
                uncertain = True

            chosen = [
                t["id"] for t in self._find_tracks(rest)
            ] or [t["id"] for t in self._find_artist(rest)]
            self.uncertain = uncertain
            return do(
                "playlist_create", name=name, parent=parent,
                track_ids=chosen if has(r"\bcon\b") else []
            )

        missing = [("say", "Non trovo questa playlist. " + (
            "Hai: " + ", ".join(f"«{n}»" for _, n in self.playlists) + "."
            if self.playlists else "Per crearne una scrivi «crea una "
            "playlist» e il nome."
        ))]

        # ---- modificare ----
        adding = has(r"\b(aggiungi\w*|metti\w*|inserisci\w*|salva\w*)\b") and (
            has(r"\b(alla|nella|in|a|dentro)\b( \w+)? " + PLAYLIST[2:])
        ) and not has(r"\b(passa|suona|parti)\b")
        removing = has(r"\b(togli\w*|rimuovi\w*|leva\w*)\b") and has(
            r"\b(dalla|da)\b( \w+)? " + PLAYLIST[2:]
        )

        if (adding or removing) and (ids or this):
            if not editing:
                return None
            if not found:
                return missing
            return do(
                "playlist_add" if adding else "playlist_remove",
                playlist=found[-1][0], track_ids=ids
            )

        if editing:
            return None

        if has(r"\b(elimina|cancella)\b"):
            return [("say", "Per sicurezza le playlist si eliminano dalla "
                            "Libreria, con il pulsante ELIMINA.")]

        # ---- domande ----
        if has(r"^(che|cosa|quali|quante|quanti|dimmi|mostra\w*|elenc\w*)\b") or (
            has(r"\bche (playlist|brani)\b")
        ):
            return do("info", topic="playlists", ids=[
                key for key, _ in found[:1]
            ])

        # ---- suonare ----
        if has(r"\b(togli|esci|lascia|disattiva|basta|senza)\b"):
            return do("playlist_play", playlist=None, when="next")

        if not found:
            return missing

        when = "now"

        if has(r"\bfinisc\w*|\bfinit\w*|\btermin\w*|\balla fine\b"):
            when = "after"
        elif has(r"\bdopo\b|\bprossim\w*|\bpoi\b"):
            when = "next"

        # "da Festa a Relax": conta quella d'arrivo.
        return do("playlist_play", playlist=found[-1][0], when=when)

    @staticmethod
    def _playlist_name(message):
        """(nome, cartella che la contiene) con maiuscole originali."""
        match = re.search(
            PLAYLIST + r"\s+(?:(?:chiamat[ao]|di nome|nuova|che si chiama)\s+)?"
            r"(.+)", message.strip(), re.IGNORECASE
        )

        if not match:
            return "", ""

        name = re.split(
            r"\s+con\s+", match.group(2), maxsplit=1, flags=re.IGNORECASE
        )[0]
        inside = ""

        if match.group(1).lower().startswith("sotto") or re.search(
            r"\b(dentro|sotto)\b|\bnella (playlist|cartella)\b", name, re.I
        ):
            parts = re.split(
                r"\s+(?:in|dentro|sotto|nella|di|a)\s+(?:(?:la|alla)\s+)?"
                r"(?:(?:playlist|cartella)\s+)?",
                name, maxsplit=1, flags=re.IGNORECASE
            )
            name = parts[0]
            inside = parts[1] if len(parts) > 1 else ""

        trim = " \t.,;:!?\"'«»“”"
        return name.strip(trim)[:60], inside.strip(trim)

    # ==================================================
    # TRANSIZIONI DESCRITTE A PAROLE
    # ==================================================

    @staticmethod
    def _styles_in(text):
        """Tecniche nominate, nell'ordine della frase."""
        found = []

        for style, pattern in STYLE_WORDS:
            match = re.search(pattern, text)

            if not match:
                continue

            found.append((match.start(), style))
            start, end = match.span()
            size = len(match.group().split())
            # Il testo usato non deve valere anche per un'altra tecnica
            # ("drop doppio" non è pure un "drop"); nei modelli lunghi si
            # toglie solo l'ultima parola, il resto può nominarne altre.
            if size > 4:
                start = text.rfind(" ", 0, end) + 1
            text = text[:start] + " " * (end - start) + text[end:]

        return [style for _, style in sorted(found)], text

    def _parse_transition(self, text):
        """
        Transizioni descritte liberamente: più tecniche, effetti, durata,
        carattere, ordine degli stem. Le richieste semplici (una sola
        tecnica) restano alle regole di _parse.
        """
        has = lambda pattern: re.search(pattern, text) is not None

        if has(
            r"^(che|cosa|cos|quale|quali|quanto|quanti|quante|quando|perche|"
            r"come|chi|spiega\w*|dimmi)\b"
        ) or has(r"\bspesso\b|\bfrequen\w*|\bmashup\b|\bremix\w*"):
            return None

        noun = has(
            r"\btransizion\w*|\bpassagg\w*|\bmix\b|\bmix(a|are|ando|ami)\b"
        )
        # "cambia brano con..." descrive una transizione, ma "cambia,
        # qualcosa di più energico" parla del brano.
        change = has(r"\bcambia\b")
        about_music = has(
            r"\bqualcosa\b|\bmusica\b|\b(brano|canzone) (piu|meno)\b"
        )

        # ---- ordine degli stem ----
        order = []
        places = sorted(
            (match.start(), name)
            for name, words in STEMS.items()
            for match in [re.search(
                r"\b(" + "|".join(words.split()) + r")\b", text
            )] if match
        )

        if len(places) > 1 and has(
            r"\bprima\b|\bpoi\b|\binfine\b|\bfine\b|\bultim\w*|\bordine\b|"
            r"\bdopo\b"
        ) and (noun or has(r"\bentr\w+")):
            order = [name for _, name in places]
            # Le parti non nominate entrano prima di quella "per ultima".
            place = len(order) - 1 if has(
                r"\binfine\b|\bfine\b|\bultim\w*"
            ) else len(order)
            order[place:place] = [
                name for name in ("drums", "bass", "other", "vocals")
                if name not in order
            ]

        if not (noun or change or order):
            return None

        if noun and len(places) == 1 and has(r"\bprossim\w*") and has(
            r"\b(tieni|lascia|togli|solo)\b"
        ):
            # Parla di una parte dentro la transizione, non di isolarla
            # adesso: la traduce il modello AI.
            return [("talk", "Dimmi in che ordine cambiare le parti: per "
                             "esempio «nella prossima transizione prima la "
                             "batteria, poi il basso, infine la voce».")]

        styles, plain = self._styles_in(text)

        if order:
            styles = [
                s for s in styles
                if s not in ("drum_swap", "acapella_out", "bass_swap")
            ]

        # ---- quando ----
        every = has(
            r"\bsempre\b|\btutte\b|\btransizioni\b|\bpassaggi\b|"
            r"\b(da|d) ora\b|\bmixa(re|mi)?\b"
        ) and not has(r"\bprossim[ao]\b")
        now = not every and has(r"\badesso\b|\bora\b|\bsubito\b|^cambia\b")

        if has(r"\btransizioni\b"):
            if has(r"\btutte\b") and not styles and has(
                r"\b(usa|attiva|riattiva|metti|voglio)\b"
            ) and not has(SOFT) and not has(HARD):
                return [("do", "transition", {
                    "scope": "always", "styles": list(STYLES)
                })]
            if has(r"\bconsigliat\w*|\bpredefinit\w*"):
                return [("do", "transition", {
                    "scope": "always",
                    "styles": [s for s in STYLES if s in DEFAULT_STYLES]
                })]
            if has(r"\bnormali\b") and not styles:
                return [("do", "transition", {
                    "scope": "always", "reset": True
                })]

        # ---- tecniche da escludere ----
        soft = re.search(SOFT, plain) is not None
        hard = re.search(HARD, plain) is not None
        refuse = has(
            r"\bnon (usare|fare|mettere|voglio|usarmi|farmi)\b|\bescludi\w*|"
            r"\bevita\w*|\bniente\b|\bsenza\b|\btogli\b"
        )

        fed_up = has(r"\bbasta\b|\bstuf\w*|\bstanc\w*")

        if (refuse and len(styles) > 1 or fed_up and styles) and not soft and not hard:
            return [
                ("do", "allow_style", {"style": s, "enabled": False})
                for s in styles
            ]

        params = {}

        # ---- carattere ----
        if (soft or hard) and noun and not about_music:
            if hard and re.search(r"\bsi (sent|not)ono troppo\b", plain):
                soft, against = False, True
            else:
                against = refuse or has(
                    r"\bmeno\b|\btropp[oaie]\b|"
                    r"\bnon\b(?! si\b| se ne\b)"
                )
            # Un passo se è un paragone, altrimenti tutto il percorso.
            step = 1 if against or has(r"\bpiu\b") else 2
            up = soft != against

            if soft and re.search(
                r"\bnon (sono|sembrano|mi sembrano|e) ", plain
            ):
                # Una lamentela: le vorrebbe morbide.
                up = True

            params["smooth"] = step if up else -step

        # ---- durata ----
        size = re.search(r"\b(\d{1,3}) (battut\w*|second\w*)", text)

        if size:
            unit = "bars" if size.group(2).startswith("b") else "seconds"
            params[unit] = max(1, int(size.group(1)))
        elif noun and not about_music and not has(r"\b(brani|canzoni)\b"):
            longer = has(r"\blung(a|he|o|hi)\b|\ballung\w*|\bestes[aei]\b")
            shorter = has(
                r"\bcort[aeio]\b|\bbrev[ei]\b|\baccorci\w*|\brapid[aeio]\b|"
                r"\bveloc[ei]\b"
            )
            if "reverb_out" in styles and has(r"\briverbero lungo\b") and (
                len(re.findall(r"\blung", text)) == 1
            ):
                longer = False
            if longer != shorter:
                against = has(r"\bmeno\b|\btropp[oaie]\b")
                params["length"] = 1 if longer != against else -1

        if order:
            params["order"] = order

        # ---- tecniche ----
        only = has(r"\bsolo\b|\bsoltanto\b|\bsolamente\b|\besclusivamente\b")
        choose = has(r"\bo\b|\boppure\b|\balterna\w*") or (
            every and not has(r"\binsieme\b|\bcombin\w*|\bunit[aei]\b|"
                              r"\bmescol\w*")
        )

        if has(r"\balterna\w*") and len(styles) > 2:
            styles = [s for s in styles if s != "call_response"]

        if len(styles) == 1 and only and every and not refuse:
            params["styles"] = styles
        elif len(styles) == 1:
            if order and styles[0] in AS_EXTRA:
                params["extras"] = [AS_EXTRA[styles[0]]]
            elif params and not refuse:
                params["style"] = styles[0]
        elif len(styles) > 1:
            params.update(self._combine(styles, choose, bool(order)))

        if not params:
            return None

        return [("do", "transition", dict(
            params, scope="always" if every else "next",
            **({"now": True} if now else {})
        ))]

    @staticmethod
    def _combine(styles, choose, ordered):
        """Più tecniche: alternative oppure una base con degli effetti."""
        if choose and not ordered:
            return {"styles": styles}

        bases = [s for s in styles if s not in AS_EXTRA]

        if ordered:
            bases = ["stem_swap"]

        base = bases[0] if bases else styles[0]
        result = {"style": base}

        if "tempo_ride" in bases and "key_ride" in bases:
            # Il cambio di tonalità porta con sé quello di tempo, se serve.
            bases.remove("tempo_ride")

        if "key_ride" in bases:
            result["style"] = base = "key_ride"
            blend = next((s for s in styles if s in BLENDS and s not in (
                "key_ride", "double_drop", "call_response"
            )), None)
            if blend:
                result["blend"] = blend
                bases = [s for s in bases if s != blend]

        if "tempo_ride" in bases:
            # Prima si avvicinano i tempi, poi la sovrapposizione scelta.
            result["style"] = "tempo_ride"
            blend = next((s for s in styles if s in BLENDS), None)
            if blend and blend not in ("double_drop", "call_response"):
                result["blend"] = blend
                bases = [s for s in bases if s != blend]
            base = "tempo_ride"

        if len(bases) > 1:
            # Due tecniche che non si possono sommare: ne sceglie una.
            return {"styles": styles}

        extras = list(dict.fromkeys(
            AS_EXTRA[s] for s in styles
            if s in AS_EXTRA and s != base and s != result.get("blend")
        ))

        if extras:
            result["extras"] = extras

        return result

    def _parse_joined(self, clause):
        """Separa "A e B" solo se entrambe le parti hanno senso da sole."""
        parts = re.split(r"\be\b", clause)
        first = clause.split()[0]
        verbs = " ".join((ON, BACK, OFF, UP, DOWN))

        # "togli la voce e il basso": il verbo vale per tutte le parti.
        if len(parts) > 1 and first in verbs.split():
            parts = [
                part if self._any(part, verbs) or not self._any(
                    part, " ".join(STEMS.values()) + " bassi medi alti"
                )
                else f"{first} {part}"
                for part in parts
            ]

        if len(parts) > 1 and not self._find_tracks(clause):
            saved = self.last
            parsed = [self._parse(p.strip()) for p in parts if p.strip()]

            if len(parsed) > 1 and all(parsed):
                return [action for part in parsed for action in part]

            self.last = saved
        elif len(parts) > 1:
            # Con titoli di mezzo: divide solo se ogni parte è completa.
            saved = self.last
            parsed = [self._parse(p.strip()) for p in parts if p.strip()]

            if len(parsed) > 1 and all(
                p and p[0][0] == "do" for p in parsed
            ):
                return [action for part in parsed for action in part]

            self.last = saved

        return self._parse(clause) or [("unknown", clause)]

    # ==================================================
    # STRUMENTI
    # ==================================================

    @staticmethod
    def _fix_typos(text):
        words = []

        for word in text.split():
            if len(word) >= 5 and word not in VOCABULARY:
                match = get_close_matches(word, VOCABULARY, 1, 0.86)
                word = match[0] if match else word
            words.append(word)

        return " ".join(words)

    @staticmethod
    def _any(text, words):
        return any(
            re.search(rf"\b{word}\b", text) for word in words.split()
        )

    @staticmethod
    def _number(text):
        match = re.search(r"(?<![a-z\d])(\d{1,3})(?![\d:])", text)

        if match:
            return int(match.group(1))

        for word, value in NUMBER_WORDS.items():
            # "una", "uno" sono quasi sempre articoli.
            if value != 1 and re.search(rf"\b{word}\b", text):
                return value

        return None

    @staticmethod
    def _deck(text):
        match = re.search(r"\b(?:deck|piatto|canale)\s*([ab])\b", text)
        return None if not match else "ab".index(match.group(1))

    def _direction(self, text):
        """+1 aumenta, -1 riduce, 0 non specificato."""
        if self._any(text, DOWN):
            return -1
        if self._any(text, UP):
            return 1
        return 0

    def _find_pair(self, text):
        """
        Come _find_tracks, per frasi che citano due brani: se di uno c'è il
        titolo intero, accetta l'altro anche scritto a metà.
        """
        found = self._find_tracks(text)

        if len(found) != 1:
            return found

        words = f" {text} "

        for title in sorted(
            (clean_title(found[0]), title_parts(found[0])[1]),
            key=len, reverse=True
        ):
            if title and f" {title} " in words:
                before, after = words.split(f" {title} ", 1)
                break
        else:
            return found

        uncertain = self.uncertain
        first, last = self._find_tracks(before), self._find_tracks(after)
        self.uncertain = uncertain
        return [t for t in first if t is not found[0]][:1] + found + [
            t for t in last if t is not found[0]
        ][:1]

    def _find_tracks(self, text):
        """Brani citati nel testo, nell'ordine in cui compaiono."""
        words = text.split()
        found = []

        for track in self.library:
            title = clean_title(track)
            tokens = [
                t for t in title.split() if t not in STOPWORDS
            ] or title.split()

            if not tokens:
                continue

            exact = re.search(rf"\b{re.escape(title)}\b", text)

            if not exact:
                # Basta il titolo, senza l'artista scritto nel nome.
                tail = title_parts(track)[1]
                exact = len(tail) >= 4 and re.search(
                    rf"\b{re.escape(tail)}\b", text
                )

            if exact:
                found.append((
                    2.0 + len(exact.group()) / 100, exact.start(), track
                ))
                continue

            hits, places, guessed = 0, [], False

            for token in tokens:
                for index, word in enumerate(words):
                    if word in STOPWORDS:
                        continue
                    if word == token or (
                        min(len(word), len(token)) >= 4
                        and similar(word, token) >= 0.82
                    ):
                        hits += 1
                        guessed = guessed or word != token
                        places.append(index)
                        break

            share = hits / len(tokens) - (0.01 if guessed else 0)

            if share >= 0.6 and any(
                len(words[i]) >= 2 for i in places
            ):
                joined = " ".join(words[:min(places)])
                found.append((share, len(joined), track))

        # Titolo scritto senza spazi ("sexy back", "moneytrees").
        if not found:
            compact = text.replace(" ", "")
            for track in self.library:
                title = clean_title(track).replace(" ", "")
                if len(title) >= 6 and title in compact:
                    self.uncertain = True
                    found.append((1.0, compact.find(title), track))

        if not found:
            return []

        best = max(score for score, _, _ in found)
        # Le corrispondenze esatte escludono quelle parziali.
        kept = [f for f in found if f[0] >= 2 or best < 2]
        # Titolo intuito, non scritto per intero.
        self.uncertain = self.uncertain or best < 1
        kept.sort(key=lambda item: item[1])
        return [track for _, _, track in kept]

    def _find_artist(self, text):
        """Brani dell'artista citato."""
        words = set(text.split()) - STOPWORDS - {
            "della", "dello", "delle", "degli", "nella", "questa", "terza"
        }
        matches = []

        for track in self.library:
            names = str(track.get("artist", ""))

            if normalise(names) == "sconosciuto":
                names = ""

            names += " " + title_parts(track)[0]

            tokens = [
                t for t in normalise(names).split()
                if len(t) >= 4 and t not in STOPWORDS
            ]

            if any(
                token == word or (
                    len(word) >= 5 and similar(token, word) >= 0.85
                )
                for token in tokens for word in words
            ):
                matches.append(track)

        return matches

    def _target_command(self, target, text):
        """Applica acceso/spento/su/giù all'oggetto (stem, effetto, eq)."""
        kind = target["kind"]
        number = self._number(text)
        direction = self._direction(text)
        self.last = dict(target, previous=direction)
        params = {
            key: value for key, value in target.items() if key != "kind"
        }

        if self._any(text, BACK):
            params["op"] = "reset"
        elif kind == "stem" and self._any(
            text, "solo sola soltanto isola isolata isolato"
        ):
            params["op"] = "solo"
        elif number is not None:
            params.update(op="set", value=number)
        elif self._any(text, OFF):
            params["op"] = "off"
        elif direction:
            params.update(op="step", value=direction)
        else:
            params["op"] = "on"

        return [("do", kind, params)]

    # ==================================================
    # SIGNIFICATO DI UNA FRASE
    # ==================================================

    def _parse(self, raw):
        if not raw:
            return None

        text = self._fix_typos(raw)
        has = lambda pattern: re.search(pattern, text) is not None
        say = lambda *options: [("say", random.choice(options))]

        def talk(*options):
            self.only_talk = True
            return [("talk", random.choice(options))]

        do = lambda action, **params: [("do", action, params)]
        deck = self._deck(text)
        now = has(r"\b(adesso|ora|subito|immediatamente)\b")
        question = has(
            r"\b(cosa|cos|che|quale|qual|quali|quanto|quanti|quante|quando|"
            r"perche|come mai|chi)\b"
        )

        # ---- spiegazione di una transizione ----
        if has(r"\bcos\W*e\b|\bcosa (e|sono|fa|significa)\b|\bspiega\w*"):
            for style, pattern in STYLE_WORDS:
                if has(pattern):
                    return say(f"{STYLES[style]}: {STYLE_HINTS[style]}")

        # ---- playlist e transizioni su misura ----
        special = self._parse_playlist(raw) or self._parse_transition(text)

        if special:
            return special

        # ---- aiuto ----
        if has(r"\baiuto\b|\bhelp\b|\bcomandi\b|cosa (puoi|sai) fare"):
            return say(HELP)

        # ---- risposta a una proposta: serve il contesto ----
        if re.fullmatch(
            r"((si|ok|okay|dai|certo|va bene|vai|perfetto|grazie)\s*)+", raw
        ) and raw not in ("vai", "grazie", "perfetto") or re.search(
            r"\b(mettil[ao]|mettiamol[ao]|fall[ao]|suonal[ao])\b", raw
        ):
            return [("talk", "Dimmi il titolo e la metto subito.")]

        # ---- opinioni e curiosità ----
        if has(
            r"\b(parlami|parliamo|raccont\w*|pensi|storia|significa\w*|"
            r"opinione|conosci|preferisci|preferit[oaie])\b"
        ):
            return talk(
                "Su questo non so risponderti, ma posso suonarti qualcosa: "
                "dimmi un brano, un artista o un'atmosfera."
            )

        # ---- mashup e remix ----
        voice_on_base = re.search(
            r"\b(?:voce|acapella|cantato)\b(.*)\b(?:sopra|sulla|su|sul)\b"
            r"(.*)", text
        )

        if has(r"\b(mashup|remix\w*)\b") or (
            voice_on_base and has(r"\bbase\b") and not has(
                r"\bvoce nuova sulla (vecchia )?base"
            )
        ):
            if self._any(text, OFF):
                return do("mashup_off")

            base = vocal = None

            if voice_on_base:
                first = self._find_tracks(voice_on_base.group(1))
                second = self._find_tracks(voice_on_base.group(2))
                vocal = first[0]["id"] if first else None
                base = second[0]["id"] if second else None

            if not base and not vocal:
                # Due copie dello stesso brano non fanno un mashup.
                tracks = list({
                    title_parts(t)[1]: t
                    for t in reversed(self._find_pair(raw))
                }.values())[::-1]
                base = tracks[0]["id"] if tracks else None
                vocal = tracks[1]["id"] if len(tracks) > 1 else None

            if not base and not vocal and has(
                r"\bauto\w*|\bcontinu\w*|\bsempre\b|\btutt[oai]\b"
            ):
                return do("auto_mashup")

            if voice_on_base:
                return do("mashup", base=base, vocal=vocal)
            return do("mashup", base=base, vocal=vocal, free=True)

        # ---- transizioni: stile e frequenza ----
        about_mix = has(
            r"\btransizion\w*|\bpassagg\w*|\bmixa\w*|\bmix\b|\bcambi\w*|"
            # Nomi che indicano solo una transizione.
            r"\bdouble drop|\bdrop doppio|\bdoppio drop|\bfiltro doppio|"
            r"\bdoppio filtro|\bbotta e risposta|\btaglio secco|"
            r"\bspinback|\bbackspin|\bgate\b|\briser\b|\briverbero lungo|"
            r"\bscratch\w*|\brewind|\bfint[oi] drop|\bdrop fint[oi]|"
            r"\bsfida di batteri\w*|\bcambi\w* (di |la )?tonalita|"
            r"\bponte (di ritmo|ritmico|(tra|fra) (i )?generi)|"
            r"\bvoce nuova sulla (vecchia )?base|\bsospension\w*"
        )

        if about_mix and has(r"\bspesso\b|\bfrequen\w*|piu corti|prima\b"):
            return do("exit_target", step=(
                1 if has(r"\bmeno\b|piu lungh|raramente") else -1
            ))

        if has(r"suonare di piu|(brani|canzoni) (interi|piu lung\w*)"):
            return do("exit_target", step=1)

        if has(r"\btransizion\w*|\bpassagg\w*") and has(
            r"\bscegli tu\b|\bautomatic\w*|\bdecidi tu\b|\blibere?\b"
        ):
            return do("style", style=None, scope="always")

        if about_mix and not question:
            for style, pattern in STYLE_WORDS:
                if has(pattern):
                    if has(
                        r"\bnon (usare|fare|mettere|voglio)\b|\bescludi\w*|"
                        r"\bevita\w*|\bniente\b"
                    ) or self._any(text, OFF):
                        return do("allow_style", style=style, enabled=False)
                    if has(r"\banche\b|\baggiungi\b") or (
                        self._any(text, BACK)
                    ):
                        return do("allow_style", style=style, enabled=True)
                    if now or has(r"\bcambia\b|\bprossim[ao] (canzone|brano)"):
                        return do("next", style=style)
                    return do("style", style=style, scope=(
                        "always" if has(r"\bsempre\b|\btutt\w*|\btransizioni\b")
                        else "next"
                    ))

        # ---- domande ----
        if question or has(r"\bdimmi\b|\bspiega\w*"):
            why = has(r"\bperche\b|\bcome mai\b|\bspiega\w*")

            if has(r"\btransizion\w*|\bmixa\w*|\bcambi\w*") and not has(
                r"\bbrani\b"
            ):
                return do("info", topic="transition")
            if has(r"\bdopo\b|\bprossim[ao]\b"):
                return do("info", topic="next")
            if why:
                return do("info", topic="why")
            if has(r"\bcoda\b"):
                return do("info", topic="queue")
            if has(r"\bmanca\b|\bfinisce\b|\bdura\b"):
                return do("info", topic="time")
            if has(
                r"\b(brani|canzoni|libreria|musica hai|hai di)\b"
            ):
                artist = self._find_artist(raw)
                return do("info", topic="library", ids=[
                    t["id"] for t in artist
                ])
            if has(
                r"\bsuona\w*|\bcanzone\b|\bbrano\b|\bquesta\b|\bbpm\b|"
                r"\btonalita\b|\bchi canta\b|\bfacendo\b|\bascolt\w*"
            ):
                return do("info", topic="now")
            if has(r"\bconsigli\w*|\bsuggerisci\b"):
                return do("info", topic="next")

        if has(
            r"\bconsigli\w*|\bsuggerisci\w*|\bpropon\w*|\bproporresti\b"
        ):
            self.uncertain = True
            return do("info", topic="next")

        # ---- stem ----
        stems = [
            name for name, words in STEMS.items() if self._any(text, words)
        ]

        if has(r"\btutti gli (stem|strumenti)\b") or (
            self._any(text, BACK) and has(r"\btutto\b")
        ):
            return do("stem", stem=None, deck=deck, op="reset")

        if stems and not has(r"\bbase\b"):
            actions = []
            for stem in stems:
                actions += self._target_command(
                    {"kind": "stem", "stem": stem, "deck": deck}, text
                )
            return actions

        # ---- loop ----
        if has(r"\bloop\b"):
            if self._any(text, OFF) or has(r"\besci\b|\boff\b"):
                return do("loop", bars=None, deck=deck)

            amount = self._number(text) or 4

            if has(r"\bbeat\b|\bbattiti\b"):
                amount /= 4
            elif has(r"\bmezza\b"):
                amount = 0.5

            return do("loop", bars=amount, deck=deck)

        # ---- effetti ed equalizzatore ----
        if has(r"\becho\b|\beco\b|\briverbero\b"):
            return self._target_command(
                {"kind": "effect", "effect": "echo", "deck": deck}, text
            )

        if has(r"\bfiltr\w*|\bfilter\b"):
            return self._target_command(
                {"kind": "effect", "effect": "filter", "deck": deck}, text
            )

        if has(r"\beffett\w*") and self._any(text, OFF):
            return (
                do("effect", effect="echo", deck=deck, op="off")
                + do("effect", effect="filter", deck=deck, op="off")
            )

        for band, words in (
            ("bass", r"\bbassi\b|\bbasse\b"),
            ("mid", r"\bmedi\b|\bmedie\b"),
            ("high", r"\balti\b|\bacuti\b|\balte\b")
        ):
            if has(words):
                return self._target_command(
                    {"kind": "eq", "band": band, "deck": deck}, text
                )

        if has(r"\bequalizzator\w*|\beq\b"):
            return do("eq", band=None, deck=deck, op="reset")

        # ---- volume ----
        if has(r"\bvolume\b") or (
            has(r"\bmusica\b") and self._direction(text)
        ):
            return self._target_command(
                {"kind": "volume", "deck": deck}, text
            )

        # ---- brani citati ----
        tracks = self._find_tracks(raw)
        chosen = tracks[0] if tracks else None

        if not chosen:
            artist = self._find_artist(raw)
            if artist:
                chosen = {"id": [t["id"] for t in artist]}

        # "quando è uscita Alright?" è una domanda, non una richiesta.
        if chosen and question and not self._any(
            text, "metti mettere suona suonare voglio carica mixa"
        ):
            return talk("Se vuoi sentirla scrivi «metti» e il titolo.")

        if chosen:
            track_id = chosen["id"]

            if has(r"\bdopo\b|\bcoda\b|\bprossim[ao]\b|\bpiu tardi\b"):
                return do("queue_track", track_id=track_id)
            if deck is not None and has(r"\bcarica\b|\bdeck\b"):
                return do("load_track", track_id=track_id, deck=deck)
            if has(r"\bsepara\b"):
                return do("separate", track_id=track_id)
            return do("play_track", track_id=track_id)

        # ---- riproduzione ----
        if has(r"\bpausa\b|\bun attimo\b"):
            return do("pause")
        if has(r"\briprendi\b|\bcontinua\b|\bripart\w*|\bplay\b"):
            return do("resume")
        if has(
            r"\bprossim[ao]\b|\bsalta\w*|\bskip\b|\bavanti\b|"
            r"\bcambia\w*|\bun altr[ao]\b|\bnon mi piace\b"
        ):
            return do("next", style=None)
        if has(r"auto ?dj|\bfai tu\b|\bpilota automatico\b"):
            return do("auto_dj", enabled=not self._any(text, OFF))
        if has(
            r"\b(metti|fai partire|avvia|inizia|comincia|parti)\b.*"
            r"\b(musica|set|serata|festa)\b"
        ) or re.fullmatch(r"(parti|inizia|comincia|avvia|vai)", text):
            mood = self._mood(text)
            before = do("energy", value=mood) if mood is not None else []
            return before + do("auto_dj", enabled=True)
        if re.fullmatch(
            r"(stop|basta|ferma\w*( tutto| la musica)?|spegni( tutto)?)", text
        ) or has(r"\b(ferma|stop|spegni)\b.*\b(tutto|musica)\b"):
            return do("stop")

        # ---- posizione ----
        moment = re.search(r"\b(\d{1,2}):(\d{2})\b", text)

        if moment:
            return do("seek", seconds=(
                int(moment.group(1)) * 60 + int(moment.group(2))
            ), deck=deck)
        if has(r"\britornello\b|\bdrop\b|\bparte forte\b"):
            return do("seek", seconds="drop", deck=deck)
        if has(r"\binizio\b|\bda capo\b"):
            return do("seek", seconds=0, deck=deck)

        # ---- tempo ----
        if has(r"\bbpm\b|\bbattiti\b"):
            if has(r"\bautomatic\w*|\blibero\b") or self._any(text, OFF):
                return do("bpm", value=None)
            number = self._number(text)
            if number and 60 <= number <= 200:
                return do("bpm", value=number)
            return say("Quanti BPM? Per esempio «resta sui 125 bpm».")

        if has(r"\bpiu (veloce|lent[oa])\b|\baccelera\b|\brallenta\b"):
            faster = has(r"\bveloce\b|\baccelera\b")
            self.last = {"kind": "speed"}
            return do("speed", op="step", value=1 if faster else -1)
        if has(r"\bvelocita\b"):
            return do("speed", op="reset")

        # ---- energia e atmosfera ----
        if has(r"\benergia\b|\benergic\w*|\benergetic\w*"):
            self.last = {"kind": "energy"}
            number = self._number(text)
            if number is not None:
                return do("energy", value=min(100, number) / 100)
            direction = self._direction(text)
            if direction:
                return do("energy", step=direction)

        mood = self._mood(text)

        if mood is not None:
            self.uncertain = True
            self.last = {"kind": "energy"}
            return do("energy", value=mood)

        # ---- libreria ----
        if has(r"\banalizza\w*"):
            return do("analyze")
        if has(r"\bsepara\w*"):
            return do("separate", track_id=None)
        if has(r"\bsvuota\b.*\bcoda\b"):
            return do("clear_queue")
        if has(r"\bripet\w*"):
            return do("repeats", allow=not has(r"\b(non|evita|senza)\b"))

        # ---- riferimenti a ciò che è stato detto prima ----
        if self.last and (
            self._any(text, " ".join((OFF, BACK, UP, DOWN)))
            or has(r"\bancora\b|\bdi piu\b|\btropp[oai]\b|\bpoco\b")
            or re.fullmatch(r"(al |a )?\d{1,3}%?", text)
        ):
            last = dict(self.last)
            self.uncertain = True

            if has(r"\btropp[oai]\b"):
                text = "meno"
            elif has(r"\btroppo poco\b|\bpoco\b"):
                text = "piu"
            elif has(r"\bancora\b") and not self._direction(text):
                text = "meno" if last.get("previous") == -1 else "piu"

            if last["kind"] in ("energy", "speed"):
                return do(
                    last["kind"], step=self._direction(text) or 1
                ) if last["kind"] == "energy" else do(
                    "speed", op="step", value=self._direction(text) or 1
                )

            target = {k: v for k, v in last.items() if k != "previous"}
            if deck is not None:
                target["deck"] = deck
            return self._target_command(target, text)

        # ---- conversazione ----
        if has(r"\bcome (stai|va)\b|\btutto bene\b"):
            return talk(
                "Alla grande, ho le cuffie già in testa. Che musica vuoi?",
                "Benissimo! Dimmi che atmosfera cerchi e ci penso io."
            )
        if has(r"\bgrazie\b|\bperfetto\b|\bgrande\b|\bbravo\b|\bottimo\b|"
               r"\bbell[oaie]\b|\bspettacolo\b|\bmi piace\b"):
            return talk(
                "Grazie! Vuoi restare su questa energia?",
                "Mi fa piacere. Continuo così!",
                "Sempre a disposizione!"
            )
        if has(r"\bchi sei\b|\bcome ti chiami\b"):
            return talk(
                "Sono il DJ di questa app: scelgo i brani, li mixo a tempo "
                "e creo mashup con gli stem. Scrivi «aiuto» per gli esempi."
            )
        if has(r"^(ciao|salve|hey|ehi|buongiorno|buonasera|buon\w*)\b"):
            return talk(
                "Ciao! Dimmi un brano, un artista o un'atmosfera e partiamo.",
                "Ehi! Che serata facciamo? Tranquilla o si balla?"
            )
        if text == "no":
            return talk("Ok! Dimmi pure cosa vuoi che faccia.")

        return None

    @staticmethod
    def _mood(text):
        if re.search(r"\bmeno (energic|caric|moviment)", text):
            return 0.3

        for value, words in MOODS:
            for word in words.split():
                if len(word) > 3 and re.search(rf"\b{word}", text):
                    return value

        return None

    def _fallback(self, text):
        examples = (
            "metti qualcosa di tranquillo", "togli la voce",
            "prossima transizione con echo out", "cambia brano adesso",
            "cosa sta suonando", "mashup con un altro brano",
            "alza il volume", "loop di 4 battute", "avvia auto dj",
            "che brani hai", "qualcosa di piu energico"
        )
        words = set(text.split()) - STOPWORDS
        close = sorted(
            examples,
            key=lambda e: (len(words & set(e.split())), similar(text, e)),
            reverse=True
        )[:2]

        if re.search(r"\b(metti|suona|voglio|carica|cerca)\b", text):
            return (
                "Non trovo questo brano o artista nella libreria. Chiedimi "
                "«che brani hai?» per vedere l'elenco."
            )

        return (
            "Questa non l'ho capita. Forse intendevi "
            f"«{close[0]}» o «{close[1]}»? Con «aiuto» ti mostro gli esempi."
        )
