"""
Strumenti per il set: preparazione della scaletta, brano ponte, anteprima dei passaggi, voti
e ordini da eseguire più avanti («dopo la transizione con X fai Y»).
"""

import copy
import json
import re
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QProgressBar,
    QPushButton, QVBoxLayout, QWidget
)

from audio_engine import AudioEngine
from set_planner import MAX_TRACKS, build_setlist
from smart_dj import Grid, analysis_of
from transitions import BLENDS, STEM_ONLY, STYLES


# Secondi di musica prima e dopo il passaggio in anteprima.
TRIAL_BEFORE = 8.0
TRIAL_AFTER = 7.0
# Quanto dura un mashup quando poi l'Auto DJ deve riprendere (secondi).
MASHUP_LENGTH = 75.0
MASHUP_FADE = 4.0

ROLE = Qt.ItemDataRole.UserRole


class SetTools:
    """Da unire alla finestra principale."""

    def setup_set_tools(self):
        self.trial_engine = None
        # Anteprima: brani, piano, tecniche già provate.
        self.trial = None
        self._trial_loads = {}
        self.last_mix = None
        self.set_history = []
        # Dopo un mashup l'Auto DJ riprende da solo.
        self.resume_auto = False
        self.mashup_until = None
        self._clock_tick = 0

    # ==================================================
    # PAGINA
    # ==================================================

    def build_set_page(self):
        page = QWidget()
        root = QHBoxLayout(page)
        root.setContentsMargins(8, 0, 8, 8)
        root.setSpacing(10)
        root.addWidget(self._trial_box(), 1)
        root.addWidget(self._memory_box(), 1)
        return page

    @staticmethod
    def _hint(text):
        label = QLabel(text)
        label.setObjectName("artistName")
        label.setWordWrap(True)
        return label

    @staticmethod
    def _button(text, action, primary=False):
        button = QPushButton(text)
        button.clicked.connect(lambda checked=False: action())
        if primary:
            button.setObjectName("primaryButton")
        return button

    def _trial_box(self):
        box = QGroupBox("PROVA UN PASSAGGIO")
        layout = QVBoxLayout(box)
        layout.addWidget(self._hint(
            "Ascolti subito solo la transizione. Se c'è musica si ferma e "
            "poi riprende da dove era: non usarlo davanti al pubblico."
        ))
        grid = QGridLayout()
        self.trial_combos = [QComboBox(), QComboBox()]
        self.trial_style = QComboBox()
        self.trial_style.addItem("Sceglie il DJ", None)

        for style, name in STYLES.items():
            self.trial_style.addItem(name.split(" (")[0], style)

        for row, (text, combo) in enumerate((
            ("Da", self.trial_combos[0]), ("A", self.trial_combos[1]),
            ("Tecnica", self.trial_style)
        )):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(18)
            grid.addWidget(QLabel(text), row, 0)
            grid.addWidget(combo, row, 1)

        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        row = QHBoxLayout()
        row.addWidget(self._button("ASCOLTA", self.trial_from_page, True))
        row.addWidget(self._button("FERMA", self.stop_trial))
        row.addWidget(self._button(
            "UN'ALTRA", lambda: self.say(self.cmd_trial_next())
        ))
        row.addWidget(self._button(
            "TIENI", lambda: self.say(self.cmd_trial_keep())
        ))
        row.addStretch()
        layout.addLayout(row)

        self.trial_progress = QProgressBar()
        self.trial_progress.setTextVisible(False)
        self.trial_progress.setMaximumHeight(8)
        self.trial_label = self._hint("Scegli due brani e premi ASCOLTA.")
        layout.addWidget(self.trial_progress)
        layout.addWidget(self.trial_label)
        return box

    def _memory_box(self):
        box = QGroupBox("MEMORIA DEL DJ")
        layout = QVBoxLayout(box)
        layout.addWidget(self._hint(
            "Ordini, gusti e cose da ricordare. Si aggiungono scrivendo in "
            "chat: «dopo la transizione con Zombie fai un mashup tra Alright "
            "e SexyBack», «ricorda che…», «non mi piace…»."
        ))
        self.memory_view = QListWidget()
        self.memory_view.setMinimumHeight(90)
        self.memory_view.setWordWrap(True)
        self.memory_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        layout.addWidget(self.memory_view)
        row = QHBoxLayout()
        row.addWidget(self._button("DIMENTICA", self.forget_selected))
        row.addStretch()
        layout.addLayout(row)
        return box

    def build_vote_row(self):
        """Voto alla transizione in corso o appena finita."""
        row = QHBoxLayout()
        self.vote_buttons = {}

        for value, text in ((1, "👍"), (-1, "👎")):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setToolTip("Vota questo passaggio: il DJ impara")
            button.setEnabled(False)
            button.clicked.connect(
                lambda checked, v=value: self.on_vote(v if checked else 0)
            )
            self.vote_buttons[value] = button
            row.addWidget(button)

        return row

    def refresh_set_page(self):
        """Dopo un cambiamento della libreria o della memoria."""
        ready = sorted(
            self.usable_tracks(None), key=lambda t: t["title"].lower()
        )

        for combo in self.trial_combos:
            chosen = combo.currentData()
            combo.clear()
            for track in ready:
                combo.addItem(track["title"], track["id"])
            combo.setCurrentIndex(max(0, combo.findData(chosen)))

        if len(ready) > 1 and (
            self.trial_combos[0].currentData()
            == self.trial_combos[1].currentData()
        ):
            self.trial_combos[1].setCurrentIndex(
                1 if self.trial_combos[0].currentIndex() == 0 else 0
            )

        self.refresh_sources()
        self.refresh_setlist()
        self.refresh_memory()

    # ==================================================
    # SCALETTA E BRANO PONTE
    # ==================================================

    def link_kind(self, first, second):
        return self.smart_dj.link(first, second)[0]

    def make_setlist(self, playlist=None, shape=None, count=None):
        tracks = [
            t for t in self.usable_tracks(playlist or self.source)
            if self.memory.taste(t["id"]) >= 0
        ]
        deck = self.active_deck
        current = self.deck_tracks[deck]

        if not current or not self.engine.playing[deck] or (
            not analysis_of(current)
        ):
            current = None

        # Il mix già partito porta al brano dell'altro deck.
        if self.engine.transition and self.next_track:
            current = self.next_track

        picked = [i for i in self.draft if i not in self.generated]
        tracks = [
            t for t in tracks if self.can_pick(t)
            and t["id"] not in picked
            and (not current or t["id"] != current["id"])
        ]
        # Dopo i brani messi a mano si continua dall'ultimo di loro.
        current = next((
            t for t in map(self.library.get_track, reversed(picked))
            if t and analysis_of(t)
        ), current)
        name = self.source_text(playlist)

        if len(tracks) < 2:
            return (
                f"In {name} non ci sono abbastanza brani pronti e spuntati "
                "per una scaletta."
            )

        if len(tracks) > MAX_TRACKS:
            tracks = tracks[:MAX_TRACKS]

        known = {t["id"]: t for t in tracks}

        if current:
            known[current["id"]] = current

        dj = self.smart_dj
        order = build_setlist(
            [t["id"] for t in tracks],
            lambda a, b: dj.link(known[a], known[b])[1],
            lambda item: dj.energy_of(known[item]),
            current["id"] if current else None, shape, count
        )

        if playlist and playlist != self.source:
            self.set_source(playlist)

        self.generated = set(order)
        self.change_draft(picked + order)

        chain = ([current["id"]] if current else []) + order
        breaks = sum(
            self.link_kind(known[a], known[b]) is None
            for a, b in zip(chain, chain[1:])
        )
        titles = [known[item]["title"] for item in order]
        text = f"Scaletta pronta, {len(order)} brani da {name}: " + (
            ", ".join(f"«{t}»" for t in titles[:4])
        ) + ("…" if len(titles) > 4 else ".") + " " + (
            "Tutti i passaggi sono sovrapposizioni." if not breaks
            else "Un passaggio sarà uno stacco." if breaks == 1
            else f"{breaks} passaggi saranno stacchi."
        )

        if self.running != self.set_name:
            text += " Per suonarla premi AVVIA o scrivi «avvia la scaletta»."
        return text

    def release_next(self, keep=None):
        """Annulla la scelta già prenotata, se non è quella voluta."""
        if self.next_track and not self.engine.transition and (
            not self.mix_now and self.next_track["id"] != keep
        ):
            self.engine.disarm()
            self.next_track = None

    # ---- spunte in libreria: i brani che l'Auto DJ può usare ----

    def is_ticked(self, track_id):
        return track_id not in self.excluded and track_id not in self.done

    def tick_tracks(self, ids, wanted):
        """Permette o vieta all'Auto DJ di scegliere questi brani."""
        ids = set(ids)
        self.done -= ids

        if wanted:
            self.excluded -= ids
        else:
            self.excluded |= ids
            asked = self.smart_dj.queue + self.smart_dj.setlist
            if self.next_track and self.next_track["id"] in ids and (
                self.next_track["id"] not in asked
            ):
                self.release_next()

        self.settings.setValue(
            "non_spuntati", json.dumps(sorted(self.excluded))
        )
        self.out_of_tracks = False
        self.refresh_links()

    def on_track_checked(self, item, column):
        if column == 0:
            self.tick_tracks(
                [self.track_list.track_id(item)],
                item.checkState(0) == Qt.CheckState.Checked
            )

    def tick_all(self):
        """Tutti i brani mostrati; se lo sono già, nessuno."""
        ids = self.shown_track_ids()
        self.tick_tracks(ids, not all(map(self.is_ticked, ids)))

    def shown_track_ids(self):
        return [
            self.track_list.track_id(self.track_list.item(row))
            for row in range(self.track_list.count())
        ]

    def refresh_ticks(self):
        ids = self.shown_track_ids()
        ticked = sum(map(self.is_ticked, ids))
        self.count_label.setText(f"{ticked} di {len(ids)}")
        self.count_label.setToolTip(
            f"{ticked} brani spuntati su {len(ids)} mostrati"
        )
        every = bool(ids) and ticked == len(ids)
        self.tick_button.setText("✗ NESSUNO" if every else "✓ TUTTI")
        self.tick_button.setToolTip(
            "Toglie la spunta a tutti i brani mostrati" if every else
            "Spunta tutti i brani mostrati: l'Auto DJ può sceglierli"
        )

    def load_ticks(self):
        # Senza spunta: tolti dall'utente (resta alla chiusura) oppure già
        # suonati (solo per questa serata).
        self.done = set()

        try:
            self.excluded = set(json.loads(
                self.settings.value("non_spuntati", "[]")
            ))
        except (TypeError, ValueError):
            self.excluded = set()

    def no_tracks_text(self):
        """Perché l'Auto DJ non ha più niente da mettere."""
        usable = self.usable_tracks(self.source)

        if self.genres is not None and any(
            self.is_ticked(t["id"]) for t in usable
        ):
            return (
                f"Ho finito i brani di questi generi: {self.genres_text()}. "
                "Scrivi «tutti i generi» per continuare con gli altri, "
                "oppure rispunta quelli già suonati."
            )
        if usable:
            return (
                "Non ci sono altri brani spuntati e pronti"
                + (f" in {self.source_text()}" if self.source else "")
                + ". Per continuare spunta in libreria quelli che posso "
                "usare, oppure premi TUTTI."
            )
        return "Non ho brani analizzati da suonare."

    def with_bridge(self, current, following):
        """
        Se i due brani sono troppo lontani restituisce quello da mettere in
        mezzo; altrimenti il brano scelto.
        """
        dj = self.smart_dj
        asked = dj.queue + dj.setlist

        if (
            not self.bridge_check.isChecked() or self.mix_now
            or following["id"] not in asked
            or self.link_kind(current, following)
            # Un ordine riguarda proprio questo passaggio.
            or any(
                (o["when"].get("from"), o["when"].get("into"))
                == (current["id"], following["id"])
                for o in self.memory.orders
            )
        ):
            return following

        def free(playlist):
            return [
                t for t in self.usable_tracks(playlist)
                if t["id"] not in asked and self.can_pick(t) and self.memory.taste(t["id"]) >= 0
            ]

        bridge = (
            dj.find_bridge(current, following, free(self.source))
            if self.source else None
        ) or dj.find_bridge(current, following, free(None))

        if not bridge:
            return following

        self.say(
            f"Tra «{current['title']}» e «{following['title']}» i tempi sono "
            f"troppo lontani: in mezzo metto «{bridge['title']}», che si lega "
            "a tutti e due."
        )
        return bridge

    # ==================================================
    # ANTEPRIMA
    # ==================================================

    def trial_from_page(self):
        self.say(self.cmd_trial(*(
            combo.currentData() for combo in self.trial_combos
        ), self.trial_style.currentData()))

    def cmd_trial(self, first=None, second=None, style=None):
        """Fa sentire solo il passaggio tra due brani."""
        first = self.library.get_track(first) if first else (
            self.deck_tracks[self.active_deck]
        )
        second = self.library.get_track(second) if second else (
            self.next_track
        )

        if not first or not second:
            return (
                "Dimmi quali brani: «fammi sentire il passaggio tra Alright "
                "e SexyBack»."
            )

        if first["id"] == second["id"]:
            return "Per un passaggio servono due brani diversi."

        for track in (first, second):
            if not self.library.is_playable(track) or not analysis_of(track):
                return f"«{track['title']}» non è ancora pronto."

        pair = (first["id"], second["id"])
        previous = self.trial

        if not previous or previous["pair"] != pair:
            previous = None

        self.stop_trial()
        self._trial_loads = {}
        self.trial = {
            "pair": pair, "tracks": (first, second), "style": style,
            "plan": None, "state": "loading",
            "tried": previous["tried"] if previous else [],
            "sound": previous["sound"] if previous else [None, None]
        }

        for combo, track in zip(self.trial_combos, (first, second)):
            combo.setCurrentIndex(combo.findData(track["id"]))

        self.trial_style.setCurrentIndex(self.trial_style.findData(style))
        self.trial_label.setText("Carico i due brani…")

        for index, track in enumerate((first, second)):
            if self.trial["sound"][index] is None:
                self._load_trial(index, track)

        self._launch_trial()
        return (
            f"Ti faccio sentire il passaggio da «{first['title']}» a "
            f"«{second['title']}»."
        )

    def _load_trial(self, index, track):
        self._trial_loads[
            self.start_loading(track, self.on_trial_loaded)
        ] = index

    def on_trial_loaded(self, token, track, prepared, error):
        worker, _ = self.load_workers.pop(token)
        worker.wait()
        index = self._trial_loads.pop(token, None)

        # Fermata, o sostituita da un'altra coppia, durante il caricamento.
        if index is None or not self.trial or (
            self.trial["state"] != "loading"
        ):
            return

        if error:
            self.stop_trial()
            self.say(f"Non riesco a leggere «{track['title']}»: {error}")
            return

        self.trial["sound"][index] = prepared

        if prepared.get("voice") is not None:
            self.smart_dj.voices[
                self.trial["tracks"][index]["id"]
            ] = prepared["voice"]
        self._launch_trial()

    def _launch_trial(self):
        trial = self.trial

        if not trial or None in trial["sound"]:
            return

        first, second = trial["tracks"]
        plan = self._trial_plan(trial["style"])
        trial["plan"] = plan
        trial["state"] = "playing"

        if plan["style"] not in trial["tried"]:
            trial["tried"].append(plan["style"])

        if not self.trial_engine:
            self.trial_engine = AudioEngine(start_stream=False)
            self.trial_engine.background = self.engine.background

        engine = self.trial_engine
        engine.stop_all()

        for deck, track in enumerate((first, second)):
            engine.attach(deck, trial["sound"][deck], Grid(track).as_dict())

        engine.events.clear()
        engine.set_master_volume(self.engine.master_volume)
        engine.set_crossfader(0.0)
        engine.play(0)
        trial["from"] = max(0.0, plan["start_time"] - TRIAL_BEFORE)
        engine.seek(0, trial["from"])
        engine.arm_transition(plan, 0, 1)
        self.engine.monitor = engine
        self.trial_label.setText(
            "In ascolto: " + self.smart_dj.explain_transition(plan)
        )

    def _trial_plan(self, style):
        trial = self.trial
        # Una copia: l'anteprima non deve cambiare il set vero.
        dj = copy.copy(self.smart_dj)

        if style:
            dj.next_style = style
        return dj.plan_transition(
            *trial["tracks"], position=0.0,
            stems=self._trial_stems()
        )

    def _trial_stems(self):
        return all(
            self.library.has_stems(t["id"]) for t in self.trial["tracks"]
        )

    def update_trial(self):
        trial = self.trial

        if not trial or trial["state"] != "playing":
            return

        engine, plan = self.trial_engine, trial["plan"]

        while engine.events:
            kind, detail = engine.events.popleft()
            if kind == "completed":
                trial["end"] = engine.get_position(1) + TRIAL_AFTER
            elif kind == "error":
                self.say("Errore nell'anteprima: " + str(detail))
                self.stop_trial()
                return

        status = engine.get_transition_status()
        total = TRIAL_BEFORE + plan["duration_seconds"] + TRIAL_AFTER

        if "end" in trial:
            done = total - max(0.0, trial["end"] - engine.get_position(1))
        elif status["active"]:
            done = TRIAL_BEFORE + status["progress"] * plan["duration_seconds"]
        else:
            done = engine.get_position(0) - trial["from"]

        self.trial_progress.setValue(int(100 * min(1.0, done / total)))

        if "end" in trial and engine.get_position(1) >= trial["end"] or (
            not any(engine.playing)
        ):
            self.stop_trial()

    def stop_trial(self):
        """Ferma l'anteprima; la musica riprende da dove era."""
        self.engine.monitor = None

        if self.trial and self.trial["state"] != "done":
            self.trial["state"] = "done"
            self.trial["stopped"] = time.monotonic()
            self.trial.pop("end", None)
            self.trial_progress.setValue(0)
            plan = self.trial["plan"]
            self.trial_label.setText(
                "Provata: " + self.smart_dj.explain_transition(plan)
                if plan else "Anteprima annullata."
            )

    def release_trial(self):
        """Libera la memoria occupata dai brani dell'anteprima."""
        self.trial["sound"] = [None, None]
        self.trial_engine = None

    def cmd_trial_next(self):
        trial = self.trial

        if not trial or not trial["plan"]:
            return "Prima scegli due brani da provare."

        stems = self._trial_stems()
        allowed = self.smart_dj.allowed_styles
        options = sorted(
            (s for s in STYLES if s not in trial["tried"] and (
                stems or s not in STEM_ONLY
            )),
            # Prima quelle che l'Auto DJ può usare e le sovrapposizioni.
            key=lambda s: (s not in allowed, s not in BLENDS)
        )

        for style in options:
            if self._trial_plan(style)["style"] == style:
                first, second = trial["tracks"]
                self.cmd_trial(first["id"], second["id"], style)
                return f"Senti questa: {STYLES[style].split(' (')[0]}."

        trial["tried"].clear()
        return "Le hai provate tutte: se vuoi ricomincio da capo."

    def cmd_trial_keep(self):
        trial = self.trial

        if not trial or not trial["plan"]:
            return "Non hai ancora provato nessun passaggio."

        plan = trial["plan"]
        self.memory.keep(plan)
        self.refresh_memory()

        if self.next_track and (
            self.next_track["id"] == plan["track_id"]
        ):
            self.replan_mix()

        first, second = trial["tracks"]
        return (
            f"Me lo ricordo: da «{first['title']}» a «{second['title']}» "
            f"userò sempre {plan['style_name'].split(' (')[0].lower()}."
        )

    def cmd_trial_stop(self):
        if not self.trial or self.trial["state"] == "done":
            return "Non c'è nessuna anteprima in corso."

        self.stop_trial()
        return "Anteprima fermata."

    # ==================================================
    # VOTI
    # ==================================================

    def on_vote(self, value):
        self.say(self.cmd_vote(value))

    def show_vote(self):
        """Allinea i pulsanti al voto del passaggio attuale."""
        value = self.memory.vote_of(self.last_mix) if self.last_mix else 0

        for key, button in self.vote_buttons.items():
            button.setEnabled(self.last_mix is not None)
            button.setChecked(key == value)

        self.show_history_votes()

    def cmd_vote(self, value, note="", plan=None):
        """plan: un passaggio dello storico; altrimenti quello attuale."""
        # In anteprima si vota ciò che si sta ascoltando.
        trying = self.trial and self.trial["state"] == "playing"
        plan = plan or (self.trial["plan"] if trying else self.last_mix)

        if not plan:
            return "Non c'è ancora stata nessuna transizione da votare."

        self.memory.vote(plan, value, note)
        self.show_vote()
        name = STYLES[plan["style"]].split(" (")[0].lower()

        if not value:
            return "Voto tolto."

        first = self.library.get_track(plan["from_id"]) or {}
        second = self.library.get_track(plan["track_id"]) or {}
        pair = f"tra «{first.get('title')}» e «{second.get('title')}»"
        return (
            f"Segnato: {name} {pair} ti piace, lo rifarò più spesso."
            if value > 0 else
            f"Segnato: {name} {pair} non va. La prossima volta ne uso "
            "un'altra."
        )

    # ==================================================
    # MEMORIA
    # ==================================================

    def _title(self, track_id):
        track = self.library.get_track(track_id) if track_id else None
        return f"«{track['title']}»" if track else "un brano"

    def describe_when(self, when):
        kind = when["type"]

        if kind == "time":
            return "alle " + time.strftime(
                "%H:%M", time.localtime(when["at"])
            )
        if kind == "play":
            return f"quando parte {self._title(when['track'])}"
        if kind == "mashup":
            return "dopo il mashup"
        if when.get("left", 1) > 1:
            return f"dopo {when['left']} transizioni"
        if when.get("from") and when.get("into"):
            return (
                f"dopo la transizione da {self._title(when['from'])} a "
                f"{self._title(when['into'])}"
            )
        for key, text in (
            ("from", "quando finisce"), ("into", "quando è entrato"),
            ("with", "dopo la transizione con")
        ):
            if when.get(key):
                return f"{text} {self._title(when[key])}"
        if when.get("style"):
            name = STYLES[when["style"]].split(" (")[0].lower()
            return f"dopo una transizione con {name}"
        return "dopo la prossima transizione"

    def describe_then(self, actions):
        parts = []

        for name, params in actions:
            track = params.get("track_id")

            if name == "mashup":
                known = [
                    i for i in (params.get("base"), params.get("vocal")) if i
                ]
                parts.append("mashup" + (
                    " tra " + " e ".join(map(self._title, known))
                    if len(known) > 1 else
                    f" con {self._title(known[0])}" if known else ""
                ))
            elif isinstance(track, str):
                parts.append(f"metto {self._title(track)}")
            elif params.get("style"):
                parts.append(STYLES[params["style"]].split(" (")[0].lower())
            else:
                parts.append({
                    "auto_mashup": "remix continuo", "next": "cambio brano",
                    "stop": "fermo tutto", "pause": "pausa",
                    "energy": "cambio energia", "loop": "loop",
                    "playlist_play": "cambio playlist",
                    "stem": "cambio gli stem", "volume": "cambio il volume",
                    "transition": "transizione come hai chiesto"
                }.get(name, name.replace("_", " ")))

        return " e ".join(parts)

    def describe_order(self, order):
        text = self.describe_when(order["when"])

        if order["repeat"]:
            text = "ogni volta, " + text
        return f"{text}: {self.describe_then(order['then'])}"

    def refresh_memory(self):
        view = self.memory_view
        view.clear()

        def add(text, kind, item):
            row = QListWidgetItem(text)
            row.setData(ROLE, (kind, item))
            view.addItem(row)

        for order in self.memory.orders:
            if not order["hidden"]:
                add("Ordine: " + self.describe_order(order), "orders", order)
        for note in self.memory.notes:
            add("Ricordo: " + note, "notes", note)
        for track_id, value in self.memory.data["taste"].items():
            add(
                f"{'Ti piace' if value > 0 else 'Non ti piace'}: "
                f"{self._title(track_id)}", "taste", track_id
            )
        for pair, item in self.memory.data["kept"].items():
            first, second = pair.split(">")
            add(
                f"Passaggio scelto: da {self._title(first)} a "
                f"{self._title(second)} con "
                f"{STYLES[item['style']].split(' (')[0].lower()}",
                "kept", pair
            )

    def forget_selected(self):
        row = self.memory_view.currentRow()

        if row >= 0:
            kind, item = self.memory_view.item(row).data(ROLE)
            self.memory.remove(kind, item)
            self.refresh_memory()

    def cmd_remember(self, text):
        self.memory.add_note(text)
        self.refresh_memory()
        return f"Me lo segno: «{text}»."

    def cmd_forget(self, what="all", text="", track_ids=()):
        memory = self.memory

        if what == "orders":
            count = sum(not o["hidden"] for o in memory.orders)
            memory.orders.clear()
            memory.save()
            answer = (
                "Annullati gli ordini in programma." if count
                else "Non avevo ordini in programma."
            )
        elif what == "all":
            memory.notes.clear()
            memory.orders.clear()
            memory.data["taste"].clear()
            memory.save()
            answer = (
                "Ho dimenticato appunti, gusti e ordini. Restano i voti e i "
                "passaggi che hai scelto."
            )
        else:
            words = [w for w in text.split() if len(w) > 3]
            found = [
                n for n in memory.notes
                if words and all(w in n.lower() for w in words)
            ]
            liked = [i for i in track_ids if memory.taste(i)]

            for note in found:
                memory.remove("notes", note)
            memory.set_taste(liked, 0)
            answer = (
                "Fatto, dimenticato." if found or liked
                else "Non avevo niente di simile in memoria."
            )

        self.refresh_memory()
        return answer

    def cmd_taste(self, track_ids, value):
        self.memory.set_taste(track_ids, value)
        self.refresh_memory()
        names = ", ".join(self._title(i) for i in track_ids[:3]) + (
            "…" if len(track_ids) > 3 else ""
        )

        if value < 0:
            if self.next_track and self.next_track["id"] in track_ids and (
                self.next_track["id"] not in self.smart_dj.queue
            ):
                self.release_next()
            return f"Me lo ricordo: {names} non lo scelgo più da solo."
        return f"Me lo ricordo: {names} ti piace, lo sceglierò più spesso."

    def _info_memory(self, ids=None):
        rows = [
            "• " + self.memory_view.item(i).text()
            for i in range(self.memory_view.count())
        ]
        votes = self.memory.data["votes"]
        text = (
            "Mi ricordo:\n" + "\n".join(rows[:20]) if rows
            else "Per ora non ho niente in memoria."
        )

        if votes:
            good = sum(v["vote"] > 0 for v in votes)
            text += (
                f"\nHai votato {len(votes)} passaggi: {good} belli, "
                f"{len(votes) - good} brutti."
            )
        return text

    def _info_orders(self, ids=None):
        rows = [
            "• " + self.describe_order(o)
            for o in self.memory.orders if not o["hidden"]
        ]
        return "In programma:\n" + "\n".join(rows) if rows else (
            "Non ho ordini in programma."
        )

    def _info_history(self, ids=None):
        if not self.set_history:
            return "Non ho ancora fatto transizioni in questo set."

        return "Finora:\n" + "\n".join(
            f"• {self._title(p['from_id'])} → {self._title(p['track_id'])}: "
            f"{STYLES[p['style']].split(' (')[0].lower()}"
            for p in self.set_history[-12:]
        )

    def cmd_bridge(self, enabled):
        self.bridge_check.setChecked(enabled)
        return (
            "Va bene, se serve metto un brano ponte." if enabled
            else "Va bene, niente più brani ponte."
        )

    # ==================================================
    # ORDINI PROGRAMMATI
    # ==================================================

    def cmd_order(self, when, then, repeat=False):
        """«Dopo la transizione con X fai Y»."""
        when = dict(when)
        deck = self.active_deck
        playing = self.engine.playing[deck]
        current = self.deck_tracks[deck] if playing else None

        if self.engine.transition and self.next_track:
            current = self.next_track

        for name, params in then:
            problem = self._mashup_problem(params) if name == "mashup" else ""
            if problem:
                return problem

        if when.get("from") == "current":
            if not current:
                return "Adesso non suona niente: dimmi dopo quale brano."
            when["from"] = current["id"]

        if when["type"] == "end":
            # Alcune cose vanno preparate mentre il brano suona ancora.
            ahead = all(self._ahead(name, params) for name, params in then)
            track = when.pop("track")
            track = current["id"] if track == "current" and current else track

            if track == "current":
                return "Adesso non suona niente: dimmi dopo quale brano."
            if ahead and current and current["id"] == track:
                return " ".join(filter(None, self.run_order(then)))

            when = {"type": "play", "track": track} if ahead else {
                "type": "mix", "from": track
            }

        order = self.memory.add_order(when, then, repeat)
        self.refresh_memory()
        text = "Me lo ricordo: " + self.describe_order(order) + "."
        return text + self._make_it_happen(when, current)

    @staticmethod
    def _ahead(name, params):
        """Azioni che riguardano il brano o la transizione successiva."""
        return name in ("play_track", "queue_track", "mashup") or (
            name in ("style", "transition")
        )

    def _mashup_problem(self, params):
        base, vocal = (
            self.library.get_track(params[key]) if params.get(key) else None
            for key in ("base", "vocal")
        )

        for track in (base, vocal):
            if track and not (
                analysis_of(track) and self.library.has_stems(track["id"])
            ):
                return (
                    f"Per il mashup «{track['title']}» deve prima avere gli "
                    "stem: richiedimelo quando è pronto."
                )

        if base and vocal and not (
            self.smart_dj.plan_mashup(base, vocal)["sync"]
        ):
            return (
                f"«{base['title']}» e «{vocal['title']}» hanno tempi troppo "
                "diversi per un mashup: dimmi un'altra coppia."
            )
        return ""

    def _make_it_happen(self, when, current):
        """Mette in coda i brani di cui parla l'ordine, se serve."""
        if when["type"] != "mix":
            return ""

        queue = self.smart_dj.queue
        here = current["id"] if current else None
        first = when.get("from")
        last = when.get("into") or when.get("with")
        added = []

        if first and last:
            if first == here:
                if last in queue:
                    queue.remove(last)
                queue.insert(0, last)
                added = [last]
            else:
                for track_id in (first, last):
                    if track_id in queue:
                        queue.remove(track_id)
                place = 0 if first == (self.next_track or {}).get("id") else (
                    len(queue)
                )
                queue[place:place] = [first, last]
                added = [first, last]
        elif last and last != here and last not in queue and (
            last not in self.smart_dj.setlist
            and last != (self.next_track or {}).get("id")
        ):
            queue.append(last)
            added = [last]

        if added:
            self.release_next(queue[0])

        text = (
            " Metto in coda " + " e ".join(map(self._title, added)) + "."
            if added else ""
        )

        if not self.auto_dj:
            text += " " + (self.start_auto_dj() or "")
        return text

    def check_orders(self, event, plan=None, track=None):
        """Esegue gli ordini il cui momento è arrivato."""
        ready = []

        for order in list(self.memory.orders):
            when = order["when"]

            if when["type"] != event:
                continue
            if event == "time" and when["at"] > time.time():
                continue
            if event == "play" and when["track"] != track["id"]:
                continue
            if event == "mix":
                pair = (plan["from_id"], plan["track_id"])
                if (
                    when.get("from") not in (None, pair[0])
                    or when.get("into") not in (None, pair[1])
                    or when.get("with") not in (None, *pair)
                    or when.get("style") not in (None, plan["style"])
                ):
                    continue
                if when.get("left", 1) > 1:
                    when["left"] -= 1
                    self.memory.save()
                    continue

            if order["repeat"]:
                if "every" in when:
                    when["left"] = when["every"]
                    self.memory.save()
            else:
                self.memory.remove("orders", order)
            ready.append(order)

        if not ready:
            return

        self.refresh_memory()

        for order in ready:
            if not order["hidden"]:
                self.say("Come d'accordo: " + (
                    self.describe_then(order["then"])
                ) + ".")
            try:
                for answer in self.run_order(
                    order["then"], event == "time"
                ):
                    self.say(answer)
            except Exception as error:
                # Per esempio un brano tolto nel frattempo dalla libreria.
                self.say(f"Non riesco a eseguire l'ordine: {error}")

    def run_order(self, actions, now=False):
        """
        Esegue le azioni di un ordine. Se non hanno fretta, brani e mashup
        entrano al prossimo cambio, non tagliando quello che suona.
        """
        answers = []

        for name, params in actions:
            params = dict(params)

            if name in ("play_track", "queue_track") and not now:
                name, params["first"] = "queue_track", True
            elif name == "mashup" and not now:
                params["later"] = True

            answers.append(self.run_command(name, params))
        return answers

    def put_next(self, track):
        """Il brano diventa il prossimo, al posto di quello prenotato."""
        queue = self.smart_dj.queue

        if track["id"] in queue:
            queue.remove(track["id"])

        queue.insert(0, track["id"])
        self.release_next(track["id"])

    # ==================================================
    # MASHUP DENTRO IL SET
    # ==================================================

    def drop_mashup(self, keep=None):
        """Annulla il mashup in preparazione, se la base non è "keep"."""
        for order in list(self.memory.orders):
            if order["hidden"] and order["when"]["into"] != keep:
                self.memory.remove("orders", order)

    def lead_to_mashup(self, base, vocal, later):
        """Porta prima in pista la base con un mix, poi ci mette la voce."""
        problem = self._mashup_problem({
            "base": base["id"], "vocal": vocal["id"]
        })

        if problem:
            return problem

        # Un solo mashup alla volta in preparazione.
        self.drop_mashup()
        self.memory.add_order(
            {"type": "mix", "into": base["id"]},
            [["mashup", {"base": base["id"], "vocal": vocal["id"]}]],
            hidden=True
        )
        plan = (
            f"ci metto sopra la voce di «{vocal['title']}»."
        )

        if later:
            self.put_next(base)
            if not self.auto_dj:
                self.start_auto_dj()
            return (
                f"Il mashup parte al prossimo cambio: entra "
                f"«{base['title']}» e {plan} Se lo vuoi subito scrivi "
                "«prossima»."
            )

        answer = self.mix_next(base)
        return f"{answer or ''} Appena è entrato {plan}".strip()

    def mashup_started(self, base_deck):
        """Con l'Auto DJ in attesa il mashup ha una fine."""
        self.mashup_until = None

        if not self.resume_auto:
            return

        grid = Grid(self.deck_tracks[base_deck])
        now = self.engine.get_position(base_deck)
        # Deve restare musica per il mix successivo.
        end = min(now + MASHUP_LENGTH, grid.duration - 45.0)
        end = max(end, now + 20.0)
        bar = round(grid.position(end))
        bar -= (bar - grid.phrase) % 8
        self.mashup_until = max(now + 15.0, grid.time(bar))

    def fade_mashup(self, base, vocal):
        """Sfuma la voce al momento giusto. Vero quando ha finito."""
        if self.mashup_until is None:
            return False

        late = self.engine.get_position(base) - self.mashup_until

        if late <= 0:
            return False

        level = max(0.0, 1.0 - late / MASHUP_FADE)
        self.engine.set_stem_volume(vocal, "vocals", level)

        if level > 0:
            return False

        self.engine.pause(vocal)
        self.engine.set_stem_volume(vocal, "vocals", 1.0)
        return True

    def mashup_finished(self):
        self.mashup_until = None

        if self.resume_auto:
            self.resume_auto = False
            self.auto_dj = True
        self.check_orders("mashup")

    def update_set_tools(self):
        self.update_trial()

        if self.trial and self.trial["state"] == "done" and (
            self.trial_engine and not self.engine.monitor
            and time.monotonic() - self.trial["stopped"] > 120
        ):
            self.release_trial()

        self._clock_tick += 1

        if self._clock_tick % 10 == 0 and not self.engine.transition and (
            not self.engine.monitor
        ):
            self.check_orders("time")

    def note_for_ai(self):
        """Ciò che il modello AI deve ricordare."""
        lines = [
            "Ti ha detto di ricordare: " + note
            for note in self.memory.notes[-15:]
        ] + [
            "In programma: " + self.describe_order(o)
            for o in self.memory.orders[:6] if not o["hidden"]
        ]

        for value, text in ((1, "Gli piacciono: "), (-1, "Non sopporta: ")):
            names = [
                self._title(i) for i, v in self.memory.data["taste"].items()
                if v == value
            ]
            if names:
                lines.append(text + ", ".join(names[:10]))

        if self.set_history:
            lines.append("Già suonati: " + ", ".join(
                re.sub("[«»]", "", self._title(p["from_id"]))
                for p in self.set_history[-6:]
            ))
        if self.smart_dj.setlist:
            lines.append("Scaletta pronta: " + ", ".join(
                self._title(i) for i in self.smart_dj.setlist[:5]
            ))
        return lines
