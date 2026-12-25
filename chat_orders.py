"""
Frasi della chat che riguardano il futuro e la memoria: ordini da eseguire
più avanti, cose da ricordare, voti, anteprime e scaletta.
"""

import re
import time

from generi import DANCE, WORDS, named_genres


COUNT = {
    "un": 1, "una": 1, "uno": 1, "due": 2, "tre": 3, "quattro": 4,
    "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9, "dieci": 10,
    "quindici": 15, "venti": 20, "trenta": 30, "mezz": 30, "mezza": 30
}
NUMBER = r"(\d{1,3}|" + "|".join(COUNT) + r")"
MIX = r"(?:transizion[ei]|passagg\w+|mix|mixaggio|cambio)"
SONG = r"(?:brani|brano|canzoni|canzone|pezzi|pezzo|traccia|tracce)"
WHEN = r"(?:quando|appena|non appena|una volta che|ogni volta che|ogni volta)"

# Momenti riconosciuti: (tipo, inizio della frase).
MOMENTS = (
    ("time", rf"(?:tra|fra) (?:un )?{NUMBER}\W?(?: (minut\w+|or[ae]|second\w+))"),
    ("time", r"(?:alle|per le) (?:ore )?\d{1,2}(?::\d{2}| e \d{2}| e mezza)?"
             r"(?! (?:battut|second|bpm))"),
    ("time", r"a (?:mezzanotte|mezzogiorno)"),
    ("every", rf"ogni {NUMBER} (?:{MIX}|{SONG})"),
    ("count", rf"(?:dopo|tra|fra) (?:altr[ie] |le prossime |i prossimi )?"
              rf"{NUMBER} (?:{MIX}|{SONG})"),
    ("mashup", r"(?:dopo|finito|quando finisce) (?:il |questo )?mashup"),
    ("mix", rf"(?:dopo|{WHEN} (?:finisc\w*|termin\w*|hai finito|hai fatto|"
            rf"fai|e finit\w)|ogni volta dopo|finita) (?:aver fatto )?"
            rf"(?:la|una|questa|quella|il|un|questo|l)? ?"
            rf"(?:prossim[ao] |cert[ao] )?{MIX}\b"),
    ("mix", r"dopo (?:lo |l |il |la |uno |un )?(?:scratch|echo out|spinback|"
            r"drop doppio|drop|riverbero|acapella|brake|gate)\b"),
    ("play", rf"{WHEN} (?:part\w*|suon\w*|mett\w*|arriv\w*|entr\w*|inizi\w*|"
             rf"cominci\w*|passi a|c e|mixi)\b"),
    ("end", rf"{WHEN} (?:finisc\w*|termin\w*|e finit\w)\b"),
    ("end", r"dopo\b")
)
# Parole con cui comincia ciò che va fatto.
DO = re.compile(
    r"\b(?:prossim[ao] transizione|fai|fa|fare|fammi|facci|metti\w*|mettere|mettici|parti|usa|usare|"
    r"passa|passare|alza|alzare|abbassa|abbassare|togli\w*|togliere|attiva|"
    r"attivare|avvia|avviare|mixa|mixare|suona|suonare|manda|mandare|cambia|"
    r"cambiare|riattiva|spegni|ferma|fermare|mashup\w*|remix\w*|prepara|"
    r"preparare|aggiungi|torna|vai|voglio|vorrei|devi|deve|dovresti|"
    r"dovrebbe|dovra|energia|volume|loop|scratch|piu|meno|un mashup)\b"
)
POLITE = re.compile(
    r"^(?:(?:e|poi|allora|ok|dj|ehi|per favore|tu|mi|ci|devi|deve|dovra|"
    r"dovresti|dovrebbe|vorrei|voglio|puoi|bisogna|che|partire|da te|"
    r"ogni tanto|diciamo)\s+)+"
)
INFINITIVE = {
    "mettere": "metti", "alzare": "alza", "abbassare": "abbassa",
    "togliere": "togli", "usare": "usa", "passare": "passa",
    "attivare": "attiva", "avviare": "avvia", "mixare": "mixa",
    "suonare": "suona", "mandare": "metti", "manda": "metti",
    "cambiare": "cambia", "fermare": "ferma", "preparare": "prepara",
    "mettici": "metti", "fare": "fai", "facci": "fai"
}
QUESTION = (
    r"^(?:che|cosa|cos|quale|quali|quanto|quanti|quante|quando|perche|come|"
    r"chi|dimmi|spiega\w*)\b"
)


def amount(word):
    return int(word) if word.isdigit() else COUNT[word]


class OrderPhrases:
    """Da unire ad AIChat."""

    def _parse_special(self, message, text):
        """Azioni, oppure None se la frase non riguarda questa parte."""
        return (
            self._parse_memory(message, text)
            or self._parse_order(text)
            or self._parse_evening(text)
            or self._parse_creative(text)
            or self._parse_trial(text)
            or self._parse_updates(text)
            or self._parse_genres(text)
            or self._parse_setlist(text)
            or self._parse_vote(message, text)
            or self._parse_taste(text)
        )

    @staticmethod
    def _parse_evening(text):
        """Serata che cresce oppure energia costante."""
        if re.search(QUESTION, text) or not re.search(
            r"\b(serata|energia|set)\b", text
        ):
            return None
        if re.search(r"\b(costante|fissa|stabile|piatta)\b", text) or (
            re.search(r"\b(non|basta|senza)\b.*\bcresc\w*", text)
        ):
            return [("do", "evening", {"rising": False})]
        if re.search(
            r"\b(cresc\w*|in crescendo|graduale|gradualmente|"
            r"(?:sale|salga|salire) (?:piano|poco a poco|man mano))\b", text
        ):
            return [("do", "evening", {"rising": True})]
        return None

    def _parse_creative(self, text):
        """Quanta fantasia nelle transizioni e durante i brani."""
        if re.search(QUESTION, text):
            return None

        subject = re.search(
            r"\b(transizion\w*|passagg\w*|mix\w*|dj)\b", text
        )
        bold = re.search(
            r"\b(creativ\w*|fantasi\w*|fantasios\w*|original\w*|"
            r"spettacol\w*|profession\w*|dj ?set)\b", text
        )
        plain = re.search(
            r"\b(pulit[eoia]|semplic[ei]|classic(?:he|a|o|hi)|primitiv\w*|"
            r"banal[ei]|noios[eoia])\b", text
        )
        less = re.search(r"\b(meno|tropp[oaie]|basta|niente|senza)\b", text)

        if re.search(
            r"\b(basta|niente|senza|togli|non fare)\b.*\btocch[io]\b", text
        ):
            return [("do", "creative", {"level": 0})]
        if re.search(r"\b(playlist|scalett\w*|brano|canzone)\b", text):
            return None
        if bold:
            if less:
                return [("do", "creative", {"step": -1})]
            if re.search(r"\bpiu\b", text):
                return [("do", "creative", {"step": 1})]
            if subject or re.search(r"\b(sii|modalita|sei|fai)\b", text):
                return [("do", "creative", {"level": 2})]
        elif plain and subject:
            if less or re.search(r"\b(primitiv|banal|noios)", text):
                return [("do", "creative", {"step": 1})]
            return [("do", "creative", {"level": 0})]
        return None

    def _named_ids(self, text):
        """Brani (o tutti quelli di un artista) citati, senza dubbi."""
        uncertain = self.uncertain
        found = self._find_tracks(text) or self._find_artist(text)
        self.uncertain = uncertain
        return [track["id"] for track in found]

    # ==================================================
    # COSE DA RICORDARE
    # ==================================================

    def _parse_memory(self, message, text):
        has = lambda pattern: re.search(pattern, text) is not None
        do = lambda action, **params: [("do", action, params)]

        if has(r"\b(?:cosa|che cosa|cos) (?:ti )?(?:ricordi|sai di me)\b") or (
            has(r"^(?:mostra\w*|dimmi) .*\bmemoria\b")
        ):
            return do("info", topic="memory")
        if has(r"\b(?:che|quali|cosa)\b.*\b(?:ordini|programma|programmato)\b"):
            return do("info", topic="orders")
        if has(
            r"\b(?:cosa|che (?:brani|canzoni)|quali (?:brani|canzoni))\b.*"
            r"\bhai (?:gia )?(?:suonato|messo|mixato)\b"
        ):
            return do("info", topic="history")
        if has(
            r"\b(?:annulla|cancella|dimentica|togli|elimina)\b.*"
            r"\b(?:ordin[ei]|programma|promemoria)\b"
        ):
            return do("forget", what="orders")
        if has(r"^(?:dimentica(?:ti)?|scorda(?:ti)?)\b"):
            if has(r"\btutto\b"):
                return do("forget", what="all")
            rest = re.sub(
                r"^\w+ (?:(?:che|di|quello che|la|il)\s+)*", "", text
            )
            return do(
                "forget", what="some", text=rest,
                track_ids=self._named_ids(rest)
            )

        match = re.match(
            r"\s*(?:ricorda(?:ti|telo)?|tieni a mente|memorizza|segnati|"
            r"non dimenticar\w*)\b[\s:,]*(?:che\b|di\b)?\s*"
            # Il modello AI a volte copia anche il segnaposto.
            r"(?:FATTO\s*:\s*)?(.*)",
            message, re.IGNORECASE | re.DOTALL
        )

        if not match:
            return None

        rest = match.group(1).strip()

        if not rest:
            return [("say", "Cosa devo ricordare?")]

        plain = self._clean(rest)
        inner = self._parse_order(plain) or self._parse_taste(plain)

        if inner:
            return inner

        # "Ricordati di usare sempre transizioni morbide": lo fa e lo tiene.
        words = plain.split(" ", 1)
        actions = []

        if words[0] in INFINITIVE or re.match(
            r"\w+ sempre\b|sempre\b", plain
        ):
            actions = self._actions_in(plain)
        return actions + do("remember", text=rest)

    @staticmethod
    def _clean(text):
        from ai_chat import normalise
        return normalise(text)

    # ==================================================
    # ORDINI
    # ==================================================

    def _hide_titles(self, text):
        """Copre i titoli: possono contenere parole che sembrano comandi."""
        from ai_chat import clean_title, title_parts

        for track in self.library:
            for title in (clean_title(track), title_parts(track)[1]):
                if len(title) >= 4:
                    text = re.sub(
                        rf"\b{re.escape(title)}\b",
                        lambda found: "§" * len(found.group()), text
                    )
        return text

    def _parse_order(self, text):
        text = POLITE.sub("", text)

        if re.search(QUESTION, text) and not re.match(
            WHEN + r"\b", text
        ) or re.search(r"\bplaylist\b|\bcartell\w*", text):
            return None

        hidden = self._hide_titles(text)

        for kind, pattern in MOMENTS:
            head = re.match(pattern, hidden)

            if head:
                start = DO.search(hidden, head.end())
                if not start:
                    continue
                result = self._make_order(
                    kind, text[:head.end()],
                    text[head.end():start.start()], text[start.start():]
                )
                if result:
                    return result

        # "Fai un mashup dopo la transizione con Zombie".
        if not DO.match(hidden):
            return None

        for kind, pattern in MOMENTS:
            for head in re.finditer(r"\b" + pattern, hidden):
                before = text[:head.start()].strip()

                if kind == "count" and re.search(
                    r"\b(?:mashup\w*|remix|voce|passaggio|transizione)$",
                    before
                ) or not before:
                    # "Un mashup tra due canzoni" non è un momento.
                    continue
                result = self._make_order(
                    kind, head.group(), text[head.end():], before
                )
                if result:
                    return result

        return None

    def _make_order(self, kind, head, about, action):
        """Ordine completo, o None se manca il momento o l'azione."""
        repeat = head.startswith("ogni")
        about = about.strip()
        when = self._moment(kind, head, about)

        if not when:
            return None
        if isinstance(when, str):
            return [("say", when)]

        actions = self._actions_in(action)

        if not actions:
            return None
        return [("do", "order", {
            "when": when, "then": [[a[1], a[2]] for a in actions],
            "repeat": repeat
        })]

    def _actions_in(self, action):
        """Comandi contenuti nella seconda parte della frase."""
        action = POLITE.sub("", action.strip() + " ").strip()
        first, _, rest = action.partition(" ")
        action = f"{INFINITIVE.get(first, first)} {rest}".strip()
        saved, self._nested = self._nested, True

        try:
            return [
                a for a in self._understand(action)
                if a[0] == "do" and a[1] != "info"
            ]
        finally:
            self._nested = saved

    def _moment(self, kind, head, about):
        if kind == "time":
            return self._clock(head)
        if kind == "mashup":
            return {"type": "mashup"}
        if kind in ("count", "every"):
            number = amount(re.search(NUMBER, re.sub(
                r"^(?:dopo|tra|fra|ogni)\b", "", head
            )).group())
            when = {"type": "mix", "left": number}
            return dict(when, every=number) if kind == "every" else when

        uncertain = self.uncertain
        found = self._find_pair(about) if about else []
        self.uncertain = uncertain
        ids = [track["id"] for track in found]
        this = re.search(
            r"\b(?:quest[ao]|quell[ao] (?:che|di adesso)|attuale)\b",
            head + " " + about
        )

        if kind in ("play", "end"):
            if ids:
                return {
                    "type": kind, "track": ids[0]
                }
            if this and kind == "end":
                return {"type": "end", "track": "current"}
            return None

        if len(ids) > 1:
            return {"type": "mix", "from": ids[0], "into": ids[1]}
        if ids:
            side = (
                "into" if re.search(r"^(?:a|ad|verso|in|su|al)\b", about)
                else "from" if re.search(r"^(?:da|dal|di)\b", about)
                else "with"
            )
            return {"type": "mix", side: ids[0]}

        styles, _ = self._styles_in(head + " " + about)

        if styles:
            return {"type": "mix", "style": styles[0]}
        if re.search(r"\b(?:tra|fra|con|da|a|verso) \w+", about) and not (
            re.search(r"\b(?:due|questi|queste) (?:canzoni|brani)\b", about)
        ):
            return (
                "Non trovo nella libreria i brani di quella transizione. "
                "Riscrivimelo con i titoli, per favore."
            )
        return {"type": "mix"}

    @staticmethod
    def _clock(head):
        now = time.time()
        later = re.match(
            rf"(?:tra|fra) (?:un )?{NUMBER}\W? (minut|or|second)", head
        )

        if later:
            size = {"minut": 60, "or": 3600, "second": 1}[later.group(2)]
            number = amount(later.group(1))
            if later.group(1).startswith("mezz"):
                number, size = 30, 60
            return {"type": "time", "at": now + number * size}

        if "mezzanotte" in head:
            hour, minute = 0, 0
        elif "mezzogiorno" in head:
            hour, minute = 12, 0
        else:
            digits = re.findall(r"\d+", head)
            hour = int(digits[0])
            minute = int(digits[1]) if len(digits) > 1 else (
                30 if "mezza" in head else 0
            )

        if hour > 24 or minute > 59:
            return None

        day = list(time.localtime(now))
        day[3:6] = hour % 24, minute, 0
        moment = time.mktime(tuple(day))
        half = 12 * 3600

        # "Alle 11" detto di sera sono le 23.
        while moment <= now:
            moment += half if 1 <= hour <= 12 and (
                "mezzogiorno" not in head
            ) else 2 * half
        return {"type": "time", "at": moment}

    # ==================================================
    # ANTEPRIME, VOTI, SCALETTA, GUSTI
    # ==================================================

    def _parse_trial(self, text):
        has = lambda pattern: re.search(pattern, text) is not None
        do = lambda action, **params: [("do", action, params)]

        if has(r"\b(?:ferma|basta|stop|togli|chiudi)\b.*\banteprim\w*"):
            return do("trial_stop")
        if has(r"\bprova(?:ne|mi|mene)? un altra?\b|\bprovane\b|"
               r"\bun altra tecnica\b|\bfammene sentire un altra\b"):
            return do("trial_next")
        if has(r"\btieni (?:sempre )?quest[ao]\b|"
               r"\busa sempre quest[ao] (?:tecnica |transizione )?"
               r"(?:tra|per) (?:quest\w|loro)\b"):
            return do("trial_keep")

        listen = has(
            r"\banteprima\b|\b(?:fammi|facci|fai) (?:sentire|ascoltare)\b|"
            r"\bprova(?:re|mi)?\b|\bcome (?:suona|sta|stanno|viene)\b"
        )

        if not listen or has(r"\bmashup\b"):
            return None

        uncertain = self.uncertain
        found = [track["id"] for track in self._find_pair(text)]
        self.uncertain = uncertain

        if not has(rf"\banteprima\b|\b{MIX}\b") and not (
            len(found) == 2 and has(r"\b(?:tra|fra|da|con|e|insieme)\b")
        ):
            return None

        styles, _ = self._styles_in(text)
        # Senza due brani: quello che suona e il prossimo.
        return do(
            "trial", first=found[0] if len(found) > 1 else None,
            second=found[1] if len(found) > 1 else (found or [None])[0],
            style=styles[0] if styles else None
        )

    def _parse_vote(self, message, text):
        has = lambda pattern: re.search(pattern, text) is not None

        if has(QUESTION) and not has(r"^che (?:bel|brutt|schif)") or (
            has(r"\bprossim[ao]\b|\btransizioni\b")
        ):
            return None

        thumb = "👍" in message or has(r"\bpollice (?:in )?su\b")
        down = "👎" in message or has(r"\bpollice (?:in )?giu\b|\bverso\b$")

        if not (thumb or down) and not has(
            r"\b(?:transizione|passaggio|mixaggio|mix)\b"
        ):
            return None

        bad = down or has(
            r"\bnon (?:mi|m) e (?:piaciut\w|andat\w)|\bnon mi (?:piace|piaceva)\b|"
            r"\bbrutt\w+|\borribil\w+|\bpessim\w+|\bfa(?:ceva)? schifo\b|"
            r"\bnon (?:era|e) (?:bell\w|venut\w bene|granche)|\bvenut\w male\b"
        )
        good = thumb or has(
            r"\bmi (?:e )?(?:piaciut\w|piace|piaceva)\b|\bbel(?:lo|la|l)?\b|"
            r"\bbellissim\w|\bottim\w\b|\bperfett\w\b|\bfantastic\w\b|"
            r"\bvenut\w bene\b|\bspettacolar\w\b"
        )

        if not (bad or good):
            return None
        return [("do", "vote", {
            "value": -1 if bad else 1, "note": message.strip()[:200]
        })]

    def _parse_updates(self, text):
        if re.fullmatch(
            r"(?:aggiorna(?:ti)?(?: l app| il programma| l'app)?|"
            r"(?:controlla|cerca|ci sono)(?: gli| se ci sono)? "
            r"aggiornamenti|che versione (?:e|è|hai|sei|ho))\W*", text
        ):
            return [("do", "updates", {})]
        return None

    def _parse_genres(self, text):
        """"Solo dance", "basta rap", "metti un po' di house"."""
        do = lambda action, **params: [("do", action, params)]

        if re.search(r"\bplaylist\b|\bscaletta\b|\btransizion|\bmashup", text):
            return None
        if re.search(
            r"\b(?:tutti i|qualsiasi|qualunque|ogni) gener[ei]\b", text
        ):
            return do("genres", names=[], op="all")
        if re.search(QUESTION, text) or not named_genres(text):
            return None

        # Ogni pezzo di frase ha il suo verbo: "basta rap, solo dance".
        only, off, on = [], [], []

        for part in re.split(
            r"\b(?=(?:solo|soltanto|solamente|basta|niente|togli|evita|senza|"
            r"anche|rimetti|di nuovo)\b)|\bnon (?=met|suon|vogl)", text
        ):
            names = named_genres(part)
            if not names:
                continue
            if re.match(r"(?:solo|soltanto|solamente)\b", part):
                only += names
            elif re.match(
                r"(?:basta|niente|togli|evita|senza|mett\w+|suon\w+|vogl\w+)\b",
                part
            ) and not text.startswith(part):
                off += names
            elif re.match(r"(?:basta|niente|togli|evita|senza)\b", part):
                off += names
            elif re.match(r"(?:anche|rimetti|di nuovo)\b", part):
                on += names

        if only:
            return do("genres", names=only, op="only")
        if off:
            return do("genres", names=off, op="off")
        if on:
            return do("genres", names=on, op="on")

        # "Metti un po' di house": un brano, solo se non c'è altro in mezzo.
        words = "|".join(f"(?:{words})" for _, words in WORDS)

        if re.fullmatch(
            r"(?:dai |ora |adesso )?(?:metti\w*|suona\w*|voglio|vorrei|"
            r"passa a|fammi (?:sentire|ascoltare))(?: un po di| un po| "
            r"qualcosa di| qualcosa| della| del| di| musica| roba| un pezzo|"
            r" una canzone| un brano| pezzo)* "
            rf"(?:{words})(?: adesso| ora| subito)?", text
        ):
            wanted = set(named_genres(text))
            if "Dance" in wanted:
                wanted |= set(DANCE)
            ids = [t["id"] for t in self.library if t.get("genre") in wanted]
            if ids:
                return do("play_track", track_id=ids)
        return None

    def _parse_setlist(self, text):
        has = lambda pattern: re.search(pattern, text) is not None
        do = lambda action, **params: [("do", action, params)]

        if has(r"\bponte\b") and not has(
            r"\bponte (?:di ritmo|ritmico|(?:tra|fra) (?:i )?generi)\b"
        ):
            off = has(r"\b(?:non|niente|senza|togli|basta|disattiva)\b")
            return do("bridge", enabled=not off)

        if has(r"\b(?:azzera|dimentica|resetta)\b.*\bsuonat[ie]\b"):
            return do("repeats", allow=True)

        saving = re.search(
            r"\bsalva\w*\b.*\bscaletta\b(?: (?:come|con(?: il)? nome))?"
            r"(.*)", text
        )
        starting = re.search(
            r"\b(?:avvia|fai partire|parti con|suona|comincia|inizia|lancia|"
            r"segui|riprendi)\b.*\bscaletta\b(.*)", text
        )

        if saving:
            return do(
                "setlist_save", name=saving.group(1).strip().capitalize()
            )
        if starting:
            lists = self._find_playlists(text)
            return do("setlist_start", playlist=(
                lists[-1][0] if lists else None
            ), name=re.sub(
                r"\b(?:adesso|ora|subito|per favore|dai)\b", "",
                starting.group(1)
            ).strip())
        if has(r"\b(?:ferma|interrompi|stop|smetti)\b.*\bscaletta\b"):
            return do("setlist_off")

        ordering = has(r"\b(?:ordina|riordina|metti in ordine)\b") and has(
            r"\b(?:playlist|brani|canzoni|libreria)\b"
        )

        if not ordering and not has(r"\bscaletta\b"):
            return None

        lists = self._find_playlists(text)
        named = lists[-1][0] if lists else None
        off = has(r"\b(?:togli|leva|rimuovi|cancella|elimina)\b")

        if not ordering and (off or has(
            r"\b(?:metti|aggiungi|inserisci)\b.*\bscaletta\b"
        )):
            songs = self._named_ids(text)
            if songs:
                return do("pick", track_ids=songs, wanted=not off)

        if has(r"\b(?:togli|annulla|cancella|elimina|basta|senza|esci)\b"):
            return do("setlist_off")
        if has(QUESTION) or has(r"\b(?:mostra\w*|vedere)\b"):
            return do("info", topic="setlist")
        if named and has(r"\b(?:suona|passa|torna)\b"):
            # Una playlist che l'utente chiama scaletta.
            return None

        size = re.search(rf"\b{NUMBER} {SONG}", text)
        shape = (
            "up" if has(
                r"\bcresc\w*|\bsal(?:e|ire|endo)\b|\bsempre piu (?:energ|car|for)"
                r"|\bpart\w+ (?:da |con )?(?:pian\w*|tranquill\w|calm\w|"
                r"lent\w)|\bfini\w* (?:\w+ )?(?:fort\w|caric\w|scatenat\w|"
                r"alla grande)"
            ) else "down" if has(
                r"\bcal(?:a|i|are|ando)\b|\bsempre piu (?:calm|tranq|lent)|"
                r"\brilassa\w*|\bscend\w*|\bpart\w+ (?:fort\w|caric\w)"
            ) else None
        )
        count = max(2, amount(size.group(1))) if size else None
        length = re.search(
            rf"\b{NUMBER} ?(or[ae]|minuti|min)\b|\bun ora\b|\bmezz ora\b", text
        )

        if length and not count:
            # Un brano resta in media circa tre minuti.
            minutes = (
                30 if "mezz" in length.group() else
                60 if length.group(1) is None else
                amount(length.group(1)) * (
                    60 if length.group(2).startswith("or") else 1
                )
            )
            count = max(2, round(minutes / 3))

        return do("setlist", playlist=named, shape=shape, count=count)

    def _parse_taste(self, text):
        has = lambda pattern: re.search(pattern, text) is not None

        if has(QUESTION) or has(
            r"\b(?:playlist|transizion\w*|passagg\w*|mashup|voce|batteria)\b"
        ):
            return None

        never = has(
            r"\bnon (?:mettere|mettermi|suonare|scegliere|voglio) "
            r"(?:mai|piu|sentire|mai piu)\b|"
            r"\bnon (?:voglio|vorrei) (?:piu )?(?:sentire|ascoltare)\b"
        )
        dislike = never or has(
            r"\bnon mi (?:piace|piacciono)\b|\b(?:odio|detesto)\b"
        )
        like = has(
            r"\bmi (?:piace|piacciono)\b|\b(?:adoro|amo)\b|"
            r"\b(?:la )?mia preferita\b|\bil mio preferito\b"
        )

        if not (dislike or like):
            return None

        found = self._named_ids(text)

        if not found:
            return None
        return [("do", "taste", {
            "track_ids": found, "value": -1 if dislike else 1
        })]
