"""
Playlist e sottocartelle: pannello nella Libreria e uso con l'Auto DJ.

Una playlist è un gruppo di brani della libreria: eliminarla non tocca né i
brani né i file. Può contenere altre playlist, e allora vale anche per i
brani delle sue sottocartelle.
"""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QInputDialog, QLabel, QMenu,
    QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget
)

from smart_dj import analysis_of


PLAYLIST_ROLE = Qt.ItemDataRole.UserRole


class PlaylistTree(QTreeWidget):
    """Albero delle playlist; accetta brani trascinati dall'elenco."""

    tracks_dropped = Signal(str)

    def __init__(self, source_list, parent=None):
        super().__init__(parent)
        self.source_list = source_list
        self.setHeaderHidden(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _target(self, event):
        if event.source() is not self.source_list:
            return None

        item = self.itemAt(event.position().toPoint())
        return item.data(0, PLAYLIST_ROLE) if item else None

    def dragEnterEvent(self, event):
        if event.source() is self.source_list:
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._target(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        target = self._target(event)

        if target:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.tracks_dropped.emit(target)
        else:
            event.ignore()


class PlaylistControls:
    """Da unire alla finestra principale."""

    # ==================================================
    # PANNELLO
    # ==================================================

    def build_playlist_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.playlist_tree = PlaylistTree(self.track_list)
        self.playlist_tree.setMinimumHeight(76)
        self.playlist_tree.setIndentation(13)
        self.playlist_tree.currentItemChanged.connect(
            lambda *_: self.search_library(self.search_input.text())
        )
        self.playlist_tree.tracks_dropped.connect(
            lambda target: self.add_selection_to(target)
        )
        self.playlist_tree.customContextMenuRequested.connect(
            self.open_playlist_menu
        )
        layout.addWidget(self.playlist_tree, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        new = QPushButton("+ NUOVA")
        new.setToolTip("Crea una playlist")
        new.clicked.connect(lambda: self.ask_new_playlist(None))
        play = QPushButton("SUONA")
        play.setObjectName("primaryButton")
        play.setToolTip("L'Auto DJ prende i brani da qui")
        menu = QMenu(play)

        for text, when in (
            ("Adesso", "now"), ("Dal prossimo brano", "next"),
            ("Quando finisce la playlist attuale", "after")
        ):
            menu.addAction(text).triggered.connect(
                lambda checked=False, moment=when: self.say(
                    self.use_playlist(self.current_playlist(), moment)
                )
            )

        play.setMenu(menu)
        row.addWidget(new, 1)
        row.addWidget(play, 1)
        layout.addLayout(row)

        self.source_label = QLabel()
        self.source_label.setObjectName("styleNote")
        self.source_label.setWordWrap(True)
        layout.addWidget(self.source_label)
        return panel

    def current_playlist(self):
        """Id della playlist selezionata; None per tutta la libreria."""
        item = self.playlist_tree.currentItem()
        return (item.data(0, PLAYLIST_ROLE) or None) if item else None

    def refresh_playlists(self, select=None):
        tree = self.playlist_tree
        chosen = select or self.current_playlist()
        closed = set()

        def visit(item):
            if not item.isExpanded() and item.childCount():
                closed.add(item.data(0, PLAYLIST_ROLE))
            for index in range(item.childCount()):
                visit(item.child(index))

        visit(tree.invisibleRootItem())
        # La radice invisibile non ha un id.
        closed.discard(None)

        tree.blockSignals(True)
        tree.clear()
        everything = QTreeWidgetItem(
            [f"Tutti i brani ({len(self.library.tracks)})"]
        )
        everything.setData(0, PLAYLIST_ROLE, "")
        tree.addTopLevelItem(everything)
        tree.setCurrentItem(everything)

        def add(parent_id, parent_item):
            for playlist_id in self.library.child_playlists(parent_id):
                name = self.library.playlists[playlist_id]["name"]
                count = len(self.library.playlist_tracks(playlist_id))
                playing = "♪ " if playlist_id == self.source else ""
                item = QTreeWidgetItem([f"{playing}{name} ({count})"])
                item.setData(0, PLAYLIST_ROLE, playlist_id)

                if parent_item is None:
                    tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)

                add(playlist_id, item)
                item.setExpanded(playlist_id not in closed)

                if playlist_id == chosen:
                    tree.setCurrentItem(item)

        add(None, None)
        tree.blockSignals(False)
        self.update_source_label()

    def update_source_label(self):
        text = "L'Auto DJ prende i brani da: " + (
            f"«{self.library.playlist_name(self.source)}»" if self.source
            else "tutta la libreria"
        )

        if self.source_after:
            text += (
                f". Poi: «{self.library.playlist_name(self.source_after)}»"
            )

        if self.genres is not None:
            text += f". Generi: {self.genres_text()}"

        self.source_label.setText(text)

    # ==================================================
    # MODIFICHE
    # ==================================================

    def ask_new_playlist(self, parent):
        inside = (
            f" dentro «{self.library.playlist_name(parent)}»"
            if parent else ""
        )
        name, accepted = QInputDialog.getText(
            self, "Nuova playlist", f"Nome della playlist{inside}:"
        )

        if not accepted or not name.strip():
            return

        created = self.library.create_playlist(name, parent)

        if not created:
            QMessageBox.warning(
                self, "Nome già usato",
                f"Esiste già una playlist «{name.strip()}»."
            )
            return

        self.refresh_library(select=created)

    def ask_rename_playlist(self):
        playlist = self.current_playlist()

        if not playlist:
            return self._select_playlist_first()

        name, accepted = QInputDialog.getText(
            self, "Rinomina playlist", "Nuovo nome:",
            text=self.library.playlist_name(playlist)
        )

        if accepted and name.strip():
            if not self.library.rename_playlist(playlist, name):
                QMessageBox.warning(
                    self, "Nome già usato",
                    f"Esiste già una playlist «{name.strip()}»."
                )
            self.refresh_library()

    def ask_delete_playlist(self):
        playlist = self.current_playlist()

        if not playlist:
            return self._select_playlist_first()

        name = self.library.playlist_name(playlist)
        inside = len(self.library.playlist_family(playlist)) - 1
        detail = f" e le sue {inside} sottocartelle" if inside > 1 else (
            " e la sua sottocartella" if inside else ""
        )
        answer = QMessageBox.question(
            self, "Elimina playlist",
            f"Elimino «{name}»{detail}? I brani restano in libreria."
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        removed = self.library.delete_playlist(playlist)

        if self.source_after in removed:
            self.source_after = None

        if self.source in removed:
            self.set_source(self.source_after)
            self.say(
                "Ho eliminato la playlist che stavo usando: ora scelgo da "
                + self.source_text() + "."
            )

        self.refresh_library()

    def _select_playlist_first(self):
        QMessageBox.information(
            self, "Nessuna playlist",
            "Seleziona prima una playlist nell'elenco a sinistra."
        )

    def selected_track_ids(self):
        return [
            self.track_list.track_id(item)
            for item in self.track_list.selectedItems()
        ]

    def add_selection_to(self, playlist):
        ids = self.selected_track_ids()

        if not ids:
            QMessageBox.information(
                self, "Nessun brano", "Seleziona prima uno o più brani."
            )
            return

        added = self.library.add_to_playlist(playlist, ids)
        self.refresh_library()
        self.status_label.setText(
            f"● {added} BRANI AGGIUNTI A "
            f"{self.library.playlist_name(playlist).upper()}"
        )

    def remove_selection(self):
        playlist = self.current_playlist()

        if playlist:
            for member in self.library.playlist_family(playlist):
                self.library.remove_from_playlist(
                    member, self.selected_track_ids()
                )
            self.refresh_library()

    def ask_delete_tracks(self):
        """Elimina dalla libreria i brani scelti, dopo una conferma."""
        tracks = [
            track for track in map(
                self.library.get_track, self.selected_track_ids()
            ) if track
        ]

        if not tracks:
            QMessageBox.information(
                self, "Nessun brano",
                "Seleziona prima uno o più brani (Ctrl o Maiusc per "
                "sceglierne diversi)."
            )
            return

        busy = self.busy_track_ids()
        free = [track for track in tracks if track["id"] not in busy]

        if not free:
            QMessageBox.information(
                self, "Brano in uso",
                "Questo brano è in un deck: carica un altro brano al suo "
                "posto e poi eliminalo." if len(tracks) == 1 else
                "Questi brani sono nei deck: carica altri brani al loro "
                "posto e poi eliminali."
            )
            return

        ids = [track["id"] for track in free]
        files = self.library.stem_files(ids)
        size = sum(path.stat().st_size for path in files) / 1024 ** 2
        # Senza l'originale gli stem sono l'unica copia del brano.
        only_copy = sum(
            not Path(track["path"]).is_file()
            and self.library.has_stems(track["id"]) for track in free
        )
        text = (
            f"Elimino «{free[0]['title']}» dalla libreria?"
            if len(free) == 1 else
            f"Elimino {len(free)} brani dalla libreria?"
        ) + (
            "\n\nSpariscono anche dalle playlist. I file musicali "
            "originali restano sul computer."
        )

        if len(free) < len(tracks):
            text += "\n\nQuelli caricati nei deck restano in libreria."
        if only_copy:
            text += (
                "\n\nAttenzione: "
                + ("non trovo il file originale" if len(free) == 1
                   else f"di {only_copy} non trovo il file originale")
                + ". Se cancelli anche gli stem non si recupera più."
            )

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Elimina brani")
        box.setText(text)
        yes = box.addButton("Elimina", QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton("Annulla", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        check = None

        if files:
            check = QCheckBox(
                f"Cancella anche gli stem (libera {size:.0f} MB)"
            )
            check.setChecked(not only_copy)
            box.setCheckBox(check)

        box.exec()

        if box.clickedButton() is yes:
            # Mentre la domanda era aperta il DJ può averne caricato uno.
            busy = self.busy_track_ids()
            self.delete_tracks(
                [i for i in ids if i not in busy],
                bool(check and check.isChecked())
            )

    def busy_track_ids(self):
        """Brani nei deck, in caricamento, in prova o prossimi nel mix."""
        tracks = list(self.deck_tracks) + [self.next_track] + [
            worker.track for worker, _ in self.load_workers.values()
        ] + list((self.trial or {}).get("tracks", ()))
        return {track["id"] for track in tracks if track}

    def delete_tracks(self, ids, stems=False):
        files = self.library.stem_files(ids) if stems else ()
        removed = self.library.remove_tracks(ids)

        if not removed:
            return

        gone = set(removed)
        self.stem_queue = [i for i in self.stem_queue if i not in gone]
        self.analysis_queue = [
            i for i in self.analysis_queue if i not in gone
        ]
        dj = self.smart_dj
        dj.queue = [i for i in dj.queue if i not in gone]
        dj.last_tracks = [i for i in dj.last_tracks if i not in gone]
        self.forget_in_setlists(gone)
        self.done -= gone
        self.tick_tracks(gone, True)

        if self.stem_worker and self.stem_worker.track["id"] in gone:
            self.stem_worker.separator.cancel()

        failed = self.library.delete_stem_files(files)
        self.refresh_library()
        self.refresh_setlist()
        self.update_stem_progress()
        self.say(
            (
                "Ho eliminato un brano dalla libreria."
                if len(removed) == 1 else
                f"Ho eliminato {len(removed)} brani dalla libreria."
            ) + (
                f" {failed} file degli stem sono in uso e non si sono "
                "cancellati." if failed else ""
            )
        )

    def fill_add_menu(self, menu):
        """Voci "aggiungi a": una per playlist, con il percorso."""
        menu.clear()

        for playlist in self.library.playlists:
            menu.addAction(
                self.library.playlist_path(playlist)
            ).triggered.connect(
                lambda checked=False, target=playlist:
                self.add_selection_to(target)
            )

        if menu.actions():
            menu.addSeparator()

        menu.addAction("Nuova playlist...").triggered.connect(
            lambda checked=False: self.new_playlist_from_selection()
        )

    def new_playlist_from_selection(self):
        ids = self.selected_track_ids()
        before = set(self.library.playlists)
        self.ask_new_playlist(None)

        for created in set(self.library.playlists) - before:
            self.library.add_to_playlist(created, ids)
            self.refresh_library()

    def open_track_menu(self, position):
        if not self.track_list.selectedItems():
            return

        menu = QMenu(self)
        self.fill_add_menu(menu.addMenu("Aggiungi a playlist"))

        if self.current_playlist():
            menu.addAction("Togli da questa playlist").triggered.connect(
                lambda checked=False: self.remove_selection()
            )

        menu.addSeparator()
        for text, wanted in (
            ("Spunta: l'Auto DJ può usarli", True),
            ("Togli la spunta", False)
        ):
            menu.addAction(text).triggered.connect(
                lambda checked=False, on=wanted: self.tick_tracks(
                    self.selected_track_ids(), on
                )
            )
        menu.addSeparator()
        self.fill_genre_menu(menu.addMenu("Genere"))
        menu.addAction("Metti in scaletta").triggered.connect(
            lambda checked=False: self.pick_tracks(
                self.selected_track_ids(), True
            )
        )
        menu.addAction("Togli dalla scaletta").triggered.connect(
            lambda checked=False: self.pick_tracks(
                self.selected_track_ids(), False
            )
        )
        menu.addSeparator()
        menu.addAction("Elimina dalla libreria...").triggered.connect(
            lambda checked=False: self.ask_delete_tracks()
        )
        menu.exec(self.track_list.viewport().mapToGlobal(position))

    def open_playlist_menu(self, position):
        item = self.playlist_tree.itemAt(position)

        if not item:
            return

        self.playlist_tree.setCurrentItem(item)
        playlist = self.current_playlist()
        menu = QMenu(self)
        entries = [
            ("Suona adesso", lambda: self.say(
                self.use_playlist(playlist, "now"))),
            ("Dal prossimo brano", lambda: self.say(
                self.use_playlist(playlist, "next")))
        ]

        if playlist:
            entries += [
                ("Nuova sottocartella...",
                 lambda: self.ask_new_playlist(playlist)),
                ("Rinomina...", self.ask_rename_playlist),
                ("Elimina...", self.ask_delete_playlist)
            ]

        for text, action in entries:
            menu.addAction(text).triggered.connect(
                lambda checked=False, run=action: run()
            )

        menu.exec(self.playlist_tree.viewport().mapToGlobal(position))

    # ==================================================
    # AUTO DJ
    # ==================================================

    def source_text(self, playlist=None):
        playlist = playlist or self.source
        return (
            f"«{self.library.playlist_name(playlist)}»" if playlist
            else "tutta la libreria"
        )

    def set_source(self, playlist):
        self.source = playlist
        self.out_of_tracks = False
        # Ha scelto un'altra fonte: la scaletta in corso si ferma.
        self.stop_setlist()
        self.refresh_setlist()
        self.settings.setValue("playlist_auto_dj", playlist or "")

        if self.source_after == playlist:
            self.source_after = None

        self.refresh_playlists()

    def mark_played(self, track):
        self.smart_dj.mark_played(track)
        self.setlist_played(track["id"])
        # Suonato: la spunta si toglie, anche alle copie dello stesso file.
        everything = self.library.get_all_tracks()
        name = self.smart_dj._song(track)
        self.done.add(track["id"])
        self.done |= self.played_ids(
            [t for t in everything if self.smart_dj._song(t) == name]
        )

    def played_ids(self, tracks):
        return self.smart_dj.played_among(
            tracks, self.library.get_all_tracks()
        )

    def usable_tracks(self, playlist):
        """Brani pronti da mixare; playlist None = tutta la libreria."""
        tracks = [
            t for t in (
                self.library.playlist_tracks(playlist) if playlist
                else self.library.get_all_tracks()
            )
            if self.library.is_playable(t) and analysis_of(t)
        ]

        if self.auto_mashup:
            tracks = [t for t in tracks if self.library.has_stems(t["id"])]

        return tracks

    def candidates(self):
        """
        Brani tra cui l'Auto DJ sceglie: quelli della playlist (o della
        libreria) con la spunta e quelli chiesti a mano.
        """
        tracks = [
            t for t in self.usable_tracks(self.source)
            if self.can_pick(t)
        ]

        present = {t["id"] for t in tracks}
        asked = self.smart_dj.queue + self.smart_dj.setlist
        waiting = [
            t for t in self.usable_tracks(None)
            if t["id"] in asked and t["id"] not in present
        ] if asked else []
        return tracks + waiting

    def advance_source(self):
        """A playlist finita passa a quella scelta come successiva."""
        if not self.source_after or self.smart_dj.setlist:
            return

        if any(
            self.can_pick(t) for t in self.usable_tracks(self.source)
        ):
            return

        finished = self.source_text()
        self.set_source(self.source_after)
        self.say(
            f"Playlist {finished} finita: passo a {self.source_text()}."
        )

    def use_playlist(self, playlist, when="now"):
        """
        L'Auto DJ prende i brani da questa playlist (None = tutta la
        libreria): "now" mixa subito, "next" dal prossimo brano, "after"
        quando ha suonato tutta la playlist attuale.
        """
        ready = self.usable_tracks(playlist)
        name = self.source_text(playlist) if playlist else (
            "tutta la libreria"
        )

        if len(ready) < 2:
            waiting = playlist and any(
                self.is_preparing(t["id"])
                for t in self.library.playlist_tracks(playlist)
            )
            return (
                f"In {name} ci sono {len(ready)} brani pronti: me ne "
                "servono almeno 2 per mixare." + (
                    " Gli altri li sto ancora preparando." if waiting else ""
                )
            )

        deck = self.active_deck
        current = self.deck_tracks[deck]
        playing = bool(current) and self.engine.playing[deck]

        if when == "after" and self.source and playing:
            if playlist == self.source:
                return f"Sto già suonando {name}."
            self.source_after = playlist
            self.update_source_label()

            if not self.auto_dj:
                self.start_auto_dj()

            return (
                f"Finiti i brani di {self.source_text()} passo a {name}."
            )

        if playing and not analysis_of(current):
            return (
                "Il brano che suona non è ancora analizzato: riprova quando "
                "ti dico che è pronto."
            )

        changing = bool(self.engine.transition)
        self.source_after = None
        self.set_source(playlist)

        if not any(self.can_pick(t) for t in ready):
            # L'ha chiesta apposta anche se era già suonata tutta.
            self.done -= {t["id"] for t in ready}
            if playing:
                self.done.add(current["id"])

        # Il brano già prenotato veniva dalla playlist precedente.
        if self.next_track and not changing and (
            when == "now" or self.next_track["id"] not in self.smart_dj.queue
        ):
            self.engine.disarm()
            self.next_track = None

        if playing and (when != "now" or changing):
            if not self.auto_dj:
                self.start_auto_dj()
            return f"Dal prossimo brano scelgo da {name}."

        # Tra i brani nuovi, quello che si lega meglio a ciò che suona.
        queue, self.smart_dj.queue = self.smart_dj.queue, []

        try:
            track = self.smart_dj.choose_next(current, self.candidates())
        finally:
            self.smart_dj.queue = queue

        answer = self.mix_next(track)
        self.auto_dj = True
        return f"Passo a {name}. {answer or ''}".strip()
