"""
Scalette fatte a mano: se ne preparano quante si vuole, ognuna con il suo
nome, e si avviano o si fermano quando si vuole. Le modifiche si salvano da
sole. L'Auto DJ segue solo quella avviata; le altre restano intatte.
"""

import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QInputDialog, QLineEdit, QMenu,
    QMessageBox, QPushButton, QVBoxLayout, QWidget
)

import theme

from smart_dj import analysis_of
from song_rows import ROLE, SongRows


UNNAMED = "Senza nome"
LINK_NOTES = {
    "sync": ("● insieme", theme.GREEN), "ride": ("◐ graduale", theme.AMBER),
    None: ("○ stacco", theme.MUTED), "": ("", None)
}


class Setlists:
    """Da unire alla finestra principale."""

    # ==================================================
    # ARCHIVIO
    # ==================================================

    def load_setlists(self):
        # nome -> id dei brani; "" è quella non ancora salvata con un nome.
        self.setlists = {"": []}
        self.set_name = ""
        # Scaletta avviata (None = nessuna) e suoi brani già suonati.
        self.running = None
        self.set_played = set()
        # Brani messi da PREPARA: rifacendolo si sostituiscono.
        self.generated = set()

        try:
            stored = json.loads(self.settings.value("scalette", "{}"))
            old = json.loads(self.settings.value("scaletta", "[]"))
            self.setlists[""] = [i for i in old if self.library.get_track(i)]
            self.settings.remove("scaletta")

            for name, ids in stored.items():
                self.setlists[str(name)] = [
                    i for i in ids if self.library.get_track(i)
                ]
        except (AttributeError, TypeError, ValueError):
            pass

        last = str(self.settings.value("scaletta_aperta", "") or "")
        self.set_name = last if last in self.setlists else ""

    def save_setlists(self):
        self.settings.setValue("scalette", json.dumps(self.setlists))
        self.settings.setValue("scaletta_aperta", self.set_name)

    @property
    def draft(self):
        """La scaletta aperta nella pagina."""
        return self.setlists[self.set_name]

    def change_draft(self, ids):
        self.setlists[self.set_name] = list(dict.fromkeys(ids))
        self.save_setlists()
        self.follow_setlist()
        self.refresh_setlist()

    @staticmethod
    def shown_name(name):
        return name or UNNAMED

    def find_setlist(self, name):
        """Il nome salvato che corrisponde, o None."""
        name = " ".join(str(name).split()).casefold()
        return next(
            (key for key in self.setlists if key and key.casefold() == name),
            None
        )

    # ==================================================
    # PAGINA
    # ==================================================

    def build_setlist_page(self):
        """A sinistra i brani da scegliere, a destra la scaletta."""
        page = QWidget()
        root = QHBoxLayout(page)
        root.setContentsMargins(8, 0, 8, 8)
        root.setSpacing(10)
        root.addWidget(self._songs_box(), 1)
        root.addWidget(self._setlist_box(), 1)
        return page

    def _songs_box(self):
        box = QGroupBox("1. SCEGLI I BRANI")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.pick_input = QLineEdit()
        self.pick_input.setPlaceholderText("Cerca titolo o artista...")
        self.pick_input.setClearButtonEnabled(True)
        self.pick_input.setMinimumWidth(110)
        self.pick_input.textChanged.connect(
            lambda _text: self.refresh_songs()
        )
        self.pick_input.returnPressed.connect(self.pick_typed)
        row.addWidget(self.pick_input, 1)
        self.pick_source = QComboBox()
        self.pick_source.setToolTip("Tutta la libreria o una playlist")
        self.pick_source.setMinimumWidth(100)
        self.pick_source.setMaximumWidth(190)
        self.pick_source.activated.connect(
            lambda _index: self.refresh_songs()
        )
        row.addWidget(self.pick_source)
        self.fit_button = QPushButton("PIÙ ADATTI")
        self.fit_button.setCheckable(True)
        self.fit_button.setToolTip(
            "Mette in cima i brani che si legano meglio all'ultimo della "
            "scaletta"
        )
        self.fit_button.toggled.connect(lambda _on: self.refresh_songs())
        row.addWidget(self.fit_button)
        layout.addLayout(row)

        self.songs_view = SongRows("Nessun brano trovato.")
        self.songs_view.setToolTip(
            "Clic su + o doppio clic per aggiungere; oppure trascina a destra"
        )
        self.songs_view.pressed_song.connect(self.toggle_song)
        self.songs_view.chosen.connect(
            lambda ids: self.pick_tracks(ids, True)
        )
        # Un brano riportato qui esce dalla scaletta.
        self.songs_view.dropped.connect(self.drop_out)
        layout.addWidget(self.songs_view, 1)
        self.songs_hint = self._hint("")
        layout.addWidget(self.songs_hint)
        return box

    def _setlist_box(self):
        box = QGroupBox("2. LA TUA SCALETTA")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.set_combo = QComboBox()
        self.set_combo.setToolTip("Le tue scalette salvate")
        self.set_combo.setMinimumWidth(110)
        self.set_combo.activated.connect(
            lambda index: self.open_setlist(self.set_combo.itemData(index))
        )
        row.addWidget(self.set_combo, 1)
        row.addWidget(self._button("NUOVA", self.ask_new_setlist))
        save = self._button("SALVA COME", self.ask_save_setlist)
        save.setToolTip(
            "Dà un nome a questa scaletta, o ne fa una copia con un altro "
            "nome. Le modifiche poi si salvano da sole."
        )
        row.addWidget(save)
        more = QPushButton("ALTRO")
        menu = QMenu(more)

        def entry(text, action):
            item = menu.addAction(text)
            item.triggered.connect(lambda checked=False: action())
            return item

        entry("Rinomina...", self.ask_rename_setlist)
        entry("Elimina...", self.ask_delete_setlist)
        entry("Svuota", self.ask_clear_setlist)
        menu.addSeparator()
        self.bridge_check = menu.addAction(
            "Brano ponte tra due tempi troppo lontani"
        )
        self.bridge_check.setCheckable(True)
        self.bridge_check.setChecked(
            str(self.settings.value("brano_ponte", "1")) != "0"
        )
        self.bridge_check.toggled.connect(
            lambda on: self.settings.setValue("brano_ponte", "1" if on else "0")
        )
        self.played_action = entry(
            "", lambda: self.say(self.cmd_repeats(True))
        )
        more.setMenu(menu)
        row.addWidget(more)
        layout.addLayout(row)

        self.setlist_view = SongRows(
            "Trascina qui i brani, oppure premi + accanto a un titolo."
        )
        self.setlist_view.setToolTip(
            "Trascina per cambiare l'ordine; ✕ o Canc per togliere"
        )
        self.setlist_view.pressed_song.connect(
            lambda track_id: self.pick_tracks([track_id], False)
        )
        self.setlist_view.removed.connect(
            lambda ids: self.pick_tracks(ids, False)
        )
        self.setlist_view.dropped.connect(self.drop_in)
        layout.addWidget(self.setlist_view, 1)

        row = QHBoxLayout()
        self.run_button = self._button("▶ AVVIA", self.toggle_setlist, True)
        row.addWidget(self.run_button)
        fill = QPushButton("PREPARA TU")
        fill.setToolTip(
            "Il DJ aggiunge in fondo i brani spuntati in Libreria, ordinati "
            "per avere i passaggi migliori"
        )
        shapes = QMenu(fill)

        for name, shape in (
            ("Energia libera", None), ("In crescendo", "up"),
            ("Sempre più calma", "down")
        ):
            shapes.addAction(name).triggered.connect(
                lambda checked=False, shape=shape: self.say(
                    self.make_setlist(shape=shape)
                )
            )

        fill.setMenu(shapes)
        row.addWidget(fill)
        self.set_state = self._hint("")
        row.addWidget(self.set_state, 1)
        layout.addLayout(row)
        return box

    def refresh_sources(self):
        """Le playlist fra cui cercare i brani."""
        combo = self.pick_source
        chosen = combo.currentData()
        combo.clear()
        combo.addItem("Tutti i brani", None)

        def add(parent, depth):
            for item in self.library.child_playlists(parent):
                name = self.library.playlists[item]["name"]
                combo.addItem("   " * depth + name, item)
                add(item, depth + 1)

        add(None, 0)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))

    def refresh_songs(self):
        """Elenco di sinistra, con il legame all'ultimo in scaletta."""
        view = self.songs_view
        words = self.pick_input.text().casefold().split()
        last = next((
            t for t in map(self.library.get_track, reversed(self.draft))
            if t and analysis_of(t)
        ), None)
        rows = []

        for track in self.usable_tracks(self.pick_source.currentData()):
            text = f"{track['title']} {track['artist']}".casefold()

            if all(word in text for word in words):
                kind, value = self.smart_dj.link(last, track) if (
                    last and last["id"] != track["id"]
                ) else ("", 0)
                rows.append((track, kind, value))

        order = {"sync": 0, "ride": 1, None: 2, "": 3}
        best = self.fit_button.isChecked() and last
        rows.sort(key=lambda row: (
            (row[0]["id"] in self.draft, order[row[1]], -row[2]) if best
            else (), row[0]["title"].casefold()
        ))
        position = view.verticalScrollBar().value()
        marked = set(view.selected_ids())
        # Se cambia solo la scaletta, l'elenco resta dov'è.
        shown = (self.pick_input.text(), self.pick_source.currentData(), best)
        view.clear()

        for track, kind, _value in rows:
            chosen = track["id"] in self.draft
            note, color = (
                (f"{self.draft.index(track['id']) + 1}° in scaletta",
                 theme.BRIGHT) if chosen else LINK_NOTES[kind]
            )
            item = view.add_song(
                track, track["title"], "✓" if chosen else "+", note, color,
                theme.MUTED if chosen else None
            )
            item.setSelected(track["id"] in marked)

        same = shown == getattr(self, "_songs_shown", None)
        view.verticalScrollBar().setValue(position if same else 0)
        self._songs_shown = shown
        self.songs_hint.setText(
            f"Dopo «{last['title']}»: ● si sovrappone, ◐ cambio graduale di "
            "tempo, ○ stacco" if last else
            "Premi + accanto a un brano, o trascinalo nella scaletta."
        )

    def refresh_setlist(self):
        self.refresh_links()
        self.set_combo.clear()

        for name in sorted(self.setlists, key=str.casefold):
            self.set_combo.addItem(
                ("▶ " if name == self.running else "")
                + f"{self.shown_name(name)} ({len(self.setlists[name])})",
                name
            )

        self.set_combo.setCurrentIndex(self.set_combo.findData(self.set_name))
        here = self.running == self.set_name
        self.run_button.setText("■ FERMA" if here else "▶ AVVIA")
        self.run_button.setToolTip(
            "Il DJ smette di seguirla e torna a scegliere fra i brani "
            "spuntati; la musica continua" if here else
            "L'Auto DJ suona questa scaletta dall'inizio"
        )
        left = len(self.smart_dj.setlist)
        self.set_state.setText(
            f"In corso: {left} "
            + ("brano" if left == 1 else "brani") + " da suonare"
            if here else
            f"In corso c'è «{self.shown_name(self.running)}»"
            if self.running is not None else "Ferma"
        )

        view = self.setlist_view
        marked = set(view.selected_ids())
        position = view.verticalScrollBar().value()
        view.clear()
        before = None
        sounding = self.deck_tracks[self.active_deck]
        sounding = sounding["id"] if sounding else None

        for index, item in enumerate(self.draft):
            track = self.library.get_track(item)

            if not track:
                continue

            done = here and item in self.set_played
            live = done and item == sounding
            note, color = LINK_NOTES[
                self.link_kind(before, track) if before
                and analysis_of(before) and analysis_of(track) else ""
            ]
            view.add_song(
                track, ("▶ " if live else "✓ " if done else "")
                + f"{index + 1}. {track['title']}", "✕", note, color,
                theme.BRIGHT if live else theme.MUTED if done else None
            ).setSelected(item in marked)
            before = track

        view.verticalScrollBar().setValue(position)
        count = len(self.smart_dj.last_tracks)
        self.played_action.setText(f"Azzera i brani già suonati ({count})")
        self.played_action.setEnabled(bool(count))
        self.refresh_songs()

    # ==================================================
    # NOMI
    # ==================================================

    def open_setlist(self, name):
        """Mostra una scaletta; quella in corso continua a suonare."""
        if name in self.setlists:
            self.set_name = name
            self.generated = set()
            self.save_setlists()
            self.refresh_setlist()

    def _ask_name(self, title, text=""):
        name, accepted = QInputDialog.getText(
            self, title, "Nome della scaletta:", text=text
        )
        name = " ".join(name.split())[:60]

        if not accepted or not name:
            return None
        if self.find_setlist(name) or name.casefold() == UNNAMED.casefold():
            QMessageBox.warning(
                self, "Nome già usato",
                f"Esiste già una scaletta «{name}»: scegli un altro nome."
            )
            return None
        return name

    def ask_new_setlist(self):
        name = self._ask_name("Nuova scaletta")

        if name:
            self.setlists[name] = []
            self.open_setlist(name)
            self.pick_input.setFocus()

    def ask_save_setlist(self):
        name = self._ask_name("Salva scaletta")

        if name:
            self.say(self.store_setlist(name))

    def store_setlist(self, name):
        """Dà un nome a quella senza nome; di una con nome fa una copia."""
        old = self.set_name
        self.setlists[name] = list(self.draft)

        if not old:
            self.setlists[""] = []
            if self.running == "":
                self.running = name

        self.open_setlist(name)
        return f"Scaletta «{name}» salvata, {len(self.draft)} brani."

    def ask_rename_setlist(self):
        old = self.set_name

        if not old:
            return self.ask_save_setlist()

        name = self._ask_name("Rinomina scaletta", old)

        if name:
            self.setlists[name] = self.setlists.pop(old)
            if self.running == old:
                self.running = name
            self.open_setlist(name)

    def _confirm(self, title, text):
        return QMessageBox.question(
            self, title, text
        ) == QMessageBox.StandardButton.Yes

    def ask_delete_setlist(self):
        name = self.set_name

        if not name:
            return self.ask_clear_setlist()

        if self._confirm(
            "Elimina scaletta",
            f"Elimino la scaletta «{name}»? I brani restano in libreria."
        ) and name in self.setlists:
            if self.running == name:
                self.stop_setlist()
            del self.setlists[name]
            self.open_setlist("")

    def ask_clear_setlist(self):
        if self.draft and self._confirm(
            "Svuota scaletta",
            f"Tolgo tutti i brani da «{self.shown_name(self.set_name)}»? "
            "I brani restano in libreria."
        ):
            if self.running == self.set_name:
                self.stop_setlist()
            self.change_draft([])

    # ==================================================
    # BRANI
    # ==================================================

    def pick_typed(self):
        """Invio nella ricerca: aggiunge il primo brano non ancora messo."""
        view = self.songs_view

        if self.pick_input.text().strip():
            track_id = next((
                i for i in (
                    view.item(row).data(ROLE) for row in range(view.count())
                ) if i not in self.draft
            ), None)

            if track_id:
                self.pick_tracks([track_id], True)
                # Si può scrivere subito il prossimo.
                self.pick_input.selectAll()

    def toggle_song(self, track_id):
        self.pick_tracks([track_id], track_id not in self.draft)

    def drop_in(self, ids, place):
        """Brani lasciati nella scaletta: nuovi, o spostati."""
        # L'elenco si ridisegna solo a trascinamento finito.
        QTimer.singleShot(0, lambda: self.pick_tracks(ids, True, place))

    def drop_out(self, ids, _place):
        gone = [i for i in ids if i in self.draft]

        if gone:
            QTimer.singleShot(0, lambda: self.pick_tracks(gone, False))

    def pick_tracks(self, ids, wanted, place=None):
        """
        Mette in fondo alla scaletta aperta (o al posto indicato), oppure
        toglie, questi brani.
        """
        if wanted:
            new = [i for i in ids if i not in self.draft]
            # Rimesso a mano, un brano già suonato si risuona.
            self.generated -= set(ids)

            for track in map(self.library.get_track, reversed(new)):
                # Se non è pronto passa davanti agli altri.
                self.prepare_track(track, first=True)

            self.set_played -= set(new)

            if place is None:
                self.change_draft(self.draft + new)
                if new:
                    self.setlist_view.scrollToBottom()
            else:
                moved = set(ids)
                self.change_draft(
                    [i for i in self.draft[:place] if i not in moved]
                    + list(ids)
                    + [i for i in self.draft[place:] if i not in moved]
                )
        else:
            gone = set(ids)
            self.change_draft([i for i in self.draft if i not in gone])

        self.status_label.setText(
            f"● SCALETTA «{self.shown_name(self.set_name).upper()}»: "
            f"{len(self.draft)} BRANI"
        )

    def forget_in_setlists(self, gone):
        """Brani eliminati dalla libreria."""
        for name, ids in self.setlists.items():
            self.setlists[name] = [i for i in ids if i not in gone]

        self.save_setlists()
        self.follow_setlist()

    # ==================================================
    # AVVIA E FERMA
    # ==================================================

    def follow_setlist(self):
        """Dà all'Auto DJ i brani ancora da suonare della scaletta avviata."""
        dj = self.smart_dj
        before = dj.setlist
        dj.setlist = [] if self.running is None else [
            i for i in self.setlists[self.running]
            if i not in self.set_played
        ]

        if self.next_track and not dj.queue and dj.setlist != before:
            # Il brano già prenotato vale solo se è ancora il prossimo.
            booked = self.next_track["id"]
            if dj.setlist or booked in before:
                self.release_next(dj.setlist[0] if dj.setlist else None)

        self.out_of_tracks = False

    def toggle_setlist(self):
        if self.running == self.set_name:
            self.say(self.stop_setlist())
        else:
            answer = self.start_setlist()
            if answer:
                self.say(answer)

    def start_setlist(self, name=None):
        name = self.set_name if name is None else name
        ids = self.setlists[name]
        title = self.shown_name(name)

        if not ids:
            return (
                f"La scaletta «{title}» è vuota: aggiungi prima qualche "
                "brano."
            )

        ready = {t["id"]: t for t in self.usable_tracks(None)}
        first = next((ready[i] for i in ids if i in ready), None)

        if not first:
            return (
                f"I brani della scaletta «{title}» non sono ancora pronti: "
                "li sto preparando, riprova fra poco."
            )

        current = self.deck_tracks[self.active_deck]
        playing = bool(current) and self.engine.playing[self.active_deck]
        self.running = name
        # Se il primo sta già suonando si continua dal secondo.
        self.set_played = {
            first["id"]
        } if playing and current["id"] == first["id"] else set()
        self.set_name = name
        self.save_setlists()
        self.follow_setlist()

        if playing:
            if not self.auto_dj:
                self.start_auto_dj()
            answer = (
                f"Scaletta «{title}» avviata: comincia dopo il brano che "
                "suona. Per farla partire subito premi MIXA ORA."
            )
        else:
            self.stop_trial()
            deck = self.active_deck
            # Fino all'avvio l'Auto DJ non deve scegliere altro.
            self.auto_dj = False
            self.engine.disarm()
            self.next_track = None

            def begin():
                self.auto_dj = True
                self.play_deck(deck)

            self.load_track(deck, first, begin)
            answer = (
                f"Scaletta «{title}» avviata: comincio con "
                f"«{first['title']}»."
            )

        self.refresh_setlist()
        return answer

    def stop_setlist(self):
        """La musica continua, ma la scaletta non si segue più."""
        if self.running is None:
            return "Nessuna scaletta è in corso."

        name = self.shown_name(self.running)
        self.running = None
        self.set_played = set()
        self.follow_setlist()
        self.refresh_setlist()
        return (
            f"Scaletta «{name}» fermata, resta salvata. Torno a scegliere io "
            "fra i brani spuntati."
        )

    def setlist_played(self, track_id):
        """Un brano è partito: se era in scaletta si va avanti."""
        if self.running is None or (
            track_id not in self.setlists[self.running]
        ):
            return

        self.set_played.add(track_id)

        if all(i in self.set_played for i in self.setlists[self.running]):
            name = self.shown_name(self.running)
            self.running = None
            self.set_played = set()
            self.say(
                f"È l'ultimo brano della scaletta «{name}»: poi continuo "
                "con i brani spuntati."
            )
        self.follow_setlist()

    # ==================================================
    # COMANDI DELLA CHAT
    # ==================================================

    def _named_setlist(self, text):
        """La scaletta nominata in fondo alla frase, o None."""
        words = " ".join(str(text or "").split()).casefold()
        return next((
            name for name in sorted(self.setlists, key=len, reverse=True)
            if name and name.casefold() in words
        ), None)

    def cmd_setlist_start(self, name="", playlist=None):
        found = self._named_setlist(name)

        if playlist and not found:
            # C'è una playlist che l'utente chiama scaletta.
            return self.use_playlist(playlist)
        if name and not found:
            saved = ", ".join(f"«{n}»" for n in self.setlists if n)
            return f"Non trovo la scaletta «{name}». " + (
                f"Hai salvato: {saved}." if saved
                else "Non ne hai ancora salvate."
            )
        return self.start_setlist(found)

    def cmd_setlist_off(self):
        return self.stop_setlist()

    def cmd_setlist_save(self, name):
        name = " ".join(name.split())[:60]

        if not name:
            return "Come la chiamo? Scrivi «salva la scaletta come Festa»."
        if not self.draft:
            return "La scaletta aperta è vuota: aggiungi prima dei brani."
        if self.find_setlist(name):
            return f"Esiste già una scaletta «{name}»: dimmi un altro nome."
        return self.store_setlist(name)

    def cmd_setlist(self, playlist=None, shape=None, count=None):
        return self.make_setlist(playlist, shape, count)

    def cmd_pick(self, track_ids, wanted=True):
        if wanted:
            # Di un brano presente più volte ne basta una copia.
            songs = {}
            for track in map(self.library.get_track, track_ids):
                songs.setdefault(self.smart_dj._song(track), track["id"])
            track_ids = list(songs.values())

        self.pick_tracks(track_ids, wanted)
        names = ", ".join(f"«{self._title(i)}»" for i in track_ids[:6])
        title = self.shown_name(self.set_name)
        return (
            f"Nella scaletta «{title}»: {names}."
            if wanted else f"Tolto dalla scaletta «{title}»: {names}."
        ) + (
            " Quando vuoi scrivi «avvia la scaletta»."
            if wanted and self.running is None else ""
        )

    def _info_setlist(self, ids=None):
        name = self.set_name if self.running is None else self.running
        titles = [self._title(i) for i in self.setlists[name]]
        others = [n for n in self.setlists if n and n != name]
        text = (
            f"Scaletta «{self.shown_name(name)}»"
            + (" (in corso)" if name == self.running else "") + ":\n"
            + "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1))
        ) if titles else (
            "La scaletta è vuota. Aggiungi i brani nella scheda "
            "Scalette, oppure scrivi «prepara una scaletta»."
        )
        return text + (
            "\nAltre salvate: " + ", ".join(f"«{n}»" for n in others) + "."
            if others else ""
        )
