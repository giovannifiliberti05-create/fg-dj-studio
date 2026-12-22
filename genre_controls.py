"""Genere dei brani nella finestra: colonna, correzioni, scelta dell'Auto DJ."""

from collections import Counter

from PySide6.QtWidgets import QMenu, QPushButton

from generi import DANCE, GENRES


class GenreControls:
    """Da unire alla finestra principale."""

    # ==================================================
    # LIBRERIA
    # ==================================================

    def fill_genre_menu(self, menu):
        """Voci del menu "Genere" per i brani scelti."""
        for genre in GENRES:
            menu.addAction(genre).triggered.connect(
                lambda checked=False, name=genre: self.set_genre(name)
            )

        menu.addSeparator()
        menu.addAction("Decidi da solo").triggered.connect(
            lambda checked=False: self.set_genre(None)
        )

    def set_genre(self, genre, ids=None):
        ids = self.selected_track_ids() if ids is None else ids

        if ids:
            self.library.set_genre(ids, genre)
            self.refresh_library()
            self.check_booked_genre()

    # ==================================================
    # AUTO DJ
    # ==================================================

    def genre_button(self):
        """Pulsante con i generi che l'Auto DJ può scegliere."""
        self.genres_button = QPushButton()
        self.genres_button.setToolTip(
            "Quali generi può scegliere l'Auto DJ. Vale finché l'app resta "
            "aperta; i brani chiesti a mano o in scaletta suonano comunque"
        )
        menu = QMenu(self.genres_button)
        menu.addAction("Tutti").triggered.connect(
            lambda checked=False: self.choose_genres(None)
        )
        menu.addSeparator()
        self.genre_actions = {}

        for genre in GENRES + ("",):
            action = menu.addAction(genre or "Senza genere")
            action.setCheckable(True)
            action.triggered.connect(
                lambda checked, name=genre: self.toggle_genre(name, checked)
            )
            self.genre_actions[genre] = action

        self.genres_button.setMenu(menu)
        self.refresh_genres()
        return self.genres_button

    def refresh_genres(self):
        for genre, action in self.genre_actions.items():
            action.setChecked(self.genres is None or genre in self.genres)

        self.genres_button.setText(
            "GENERI: " + self.genres_text(short=True).upper()
        )

    def genres_text(self, short=False):
        if self.genres is None:
            return "tutti"

        names = [g or "senza genere" for g in GENRES + ("",)
                 if g in self.genres]

        if short and len(names) > 2:
            return f"{len(names)} scelti"
        return ", ".join(names)

    def toggle_genre(self, genre, wanted):
        every = set(GENRES) | {""}
        chosen = set(every if self.genres is None else self.genres)
        (chosen.add if wanted else chosen.discard)(genre)
        # Senza nessun genere non ci sarebbe niente da suonare.
        self.choose_genres(None if not chosen or chosen == every else chosen)

    def choose_genres(self, genres):
        """None = tutti; "" = i brani di cui non si sa il genere."""
        self.genres = genres
        self.out_of_tracks = False
        self.refresh_genres()
        self.update_source_label()
        self.check_booked_genre()

    def genre_allowed(self, track):
        return self.genres is None or track.get("genre", "") in self.genres

    def can_pick(self, track):
        """Brano che l'Auto DJ può scegliere da solo."""
        return self.is_ticked(track["id"]) and self.genre_allowed(track)

    def check_booked_genre(self):
        """Il brano già prenotato si cambia, se non va più bene."""
        booked = self.next_track

        if booked and not self.genre_allowed(booked) and (
            booked["id"] not in self.smart_dj.queue + self.smart_dj.setlist
        ):
            self.release_next()

    # ==================================================
    # CHAT
    # ==================================================

    def genre_counts(self):
        return Counter(
            t.get("genre") or "senza genere" for t in self.tracks_for_ai()
        )

    def cmd_genres(self, names, op):
        if op == "all":
            self.choose_genres(None)
            return "Ok, scelgo di nuovo fra tutti i generi."

        names = set(names)

        if op == "only":
            if "Dance" in names:
                names |= set(DANCE)
            ready = [
                t for t in self.usable_tracks(self.source)
                if t.get("genre") in names
            ]
            if not ready:
                return (
                    f"Non ho brani {', '.join(sorted(names))} pronti in "
                    f"{self.source_text()}, quindi lascio tutto com'è. Il "
                    "genere si corregge in Libreria con il clic destro."
                )
            present = {t["genre"] for t in ready}
            self.choose_genres(names)
            left = sum(map(self.can_pick, ready))
            return (
                "D'ora in poi scelgo solo "
                + ", ".join(g for g in GENRES if g in present)
                + f": {left} brani. Per tornare indietro scrivi «tutti i "
                "generi»."
            )

        every = set(GENRES) | {""}
        chosen = set(every if self.genres is None else self.genres)

        if op == "off":
            chosen -= names
            if not any(
                t.get("genre", "") in chosen
                for t in self.usable_tracks(self.source)
            ):
                return (
                    "Così non mi resterebbe niente da suonare: lascio tutto "
                    "com'è."
                )
        else:
            chosen |= names

        self.choose_genres(None if chosen == every else chosen)
        listed = ", ".join(g for g in GENRES if g in names)
        return (
            f"Ok, niente più {listed} da adesso." if op == "off"
            else f"Ok, scelgo anche {listed}."
        )
