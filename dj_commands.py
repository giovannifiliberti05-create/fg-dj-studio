"""
Esecuzione delle richieste della chat.

Ogni metodo cmd_* esegue un'azione prodotta da ai_chat.py e restituisce la
risposta, che descrive ciò che è successo davvero.
"""

import re

from collections import Counter
from pathlib import Path

from ai_chat import normalise, short_title
from generi import named_genres
from smart_dj import Grid, analysis_of
from transitions import DEFAULT_STYLES, EXTRAS, STYLES


STEM_TEXT = {
    "vocals": "la voce", "drums": "la batteria",
    "bass": "il basso", "other": "gli strumenti"
}
BAND_TEXT = {"bass": "Bassi", "mid": "Medi", "high": "Alti"}
EFFECT_TEXT = {"echo": "Echo", "filter": "Filtro"}


class ChatCommands:
    """Da unire alla finestra principale."""

    def run_command(self, action, params):
        if action in (
            "play_track", "next", "stop", "pause", "resume", "auto_dj",
            "mashup", "auto_mashup", "playlist_play", "load_track", "seek"
        ):
            self.stop_trial()

        return getattr(self, "cmd_" + action)(**params)

    def _deck_or_active(self, deck):
        return self.active_deck if deck is None else deck

    def _pick(self, track_id):
        """
        Un id, oppure l'elenco dei brani di un artista: in quel caso
        sceglie il più adatto tra quelli che non stanno suonando.
        """
        if not isinstance(track_id, list):
            return self.library.get_track(track_id)

        tracks = [self.library.get_track(item) for item in track_id]
        playable = [t for t in tracks if self.library.is_playable(t)]
        current = self.deck_tracks[self.active_deck]
        waiting = self.smart_dj.queue
        self.smart_dj.queue = []

        try:
            chosen = self.smart_dj.choose_next(current, playable)
        finally:
            self.smart_dj.queue = waiting

        return chosen or (playable or tracks)[0]

    # ==================================================
    # RIPRODUZIONE
    # ==================================================

    def cmd_play_track(self, track_id):
        track = self._pick(track_id)

        if not self.library.is_playable(track):
            return f"Non trovo il file di «{track['title']}» sul disco."

        playing = self.engine.playing[self.active_deck]

        for needed in (track, self.deck_tracks[self.active_deck]):
            if (
                playing and needed and not analysis_of(needed)
                and self.is_preparing(needed["id"])
            ):
                return (
                    f"Sto ancora preparando «{needed['title']}»: "
                    "richiedimelo appena ti dico che è pronto."
                )

        if playing and not analysis_of(track):
            return (
                f"«{track['title']}» non è ancora analizzato, non posso "
                "mixarlo a tempo: scrivi «analizza la libreria»."
            )

        if playing and not analysis_of(self.deck_tracks[self.active_deck]):
            return (
                "Il brano che suona non è analizzato: scrivi «analizza la "
                "libreria», poi posso mixare."
            )

        return self.mix_next(track)

    def cmd_queue_track(self, track_id, first=False):
        track = self._pick(track_id)

        if not self.library.is_playable(track) or not analysis_of(track):
            return (
                f"«{track['title']}» non è pronto: controlla che il file "
                "esista e che sia analizzato."
            )

        queue = self.smart_dj.queue

        if first:
            self.put_next(track)
            text = f"Il prossimo è «{track['title']}»."
            if not self.auto_dj and not self.resume_auto:
                text += " " + (self.start_auto_dj() or "")
            return text

        if track["id"] in queue:
            return f"«{track['title']}» è già in coda."

        queue.append(track["id"])
        self.refresh_links()

        # Primo della coda: sostituisce la scelta automatica già prenotata.
        if len(queue) == 1 and not self.engine.transition and (
            self.next_track and self.next_track["id"] != track["id"]
        ):
            self.engine.disarm()
            self.next_track = None

        text = f"In coda al posto {len(queue)}: «{track['title']}»."

        if not self.auto_dj:
            text += " " + (self.start_auto_dj() or "")

        return text

    def cmd_clear_queue(self):
        self.smart_dj.queue.clear()
        self.refresh_setlist()
        return "Coda svuotata, torno a scegliere io."

    def cmd_load_track(self, track_id, deck):
        track = self._pick(track_id)

        if self.engine.playing[deck]:
            return (
                f"Il Deck {'AB'[deck]} sta suonando: fermalo prima, oppure "
                f"scrivi «metti {track['title']}» e lo mixo."
            )

        if self.load_track(deck, track):
            return f"Carico «{track['title']}» nel Deck {'AB'[deck]}."

    def cmd_next(self, style=None):
        return self.mix_next(style=style)

    def cmd_pause(self):
        if not any(self.engine.playing):
            return "La musica è già ferma."

        self.paused_decks = [
            d for d in (0, 1) if self.engine.playing[d]
        ]
        for deck in self.paused_decks:
            self.engine.pause(deck)
        return "In pausa. Scrivi «riprendi» quando vuoi."

    def cmd_resume(self):
        if any(self.engine.playing):
            return "Sta già suonando."

        decks = getattr(self, "paused_decks", [])
        self.paused_decks = []
        decks = [d for d in decks if self.deck_tracks[d]]

        if not decks and self.deck_tracks[self.active_deck]:
            decks = [self.active_deck]

        if not decks:
            return self.start_auto_dj()

        for deck in decks:
            self.engine.play(deck)
        return "Riparto!"

    def cmd_stop(self):
        self.stop_auto_dj()
        self.engine.stop_all()
        return "Fermo tutto."

    def cmd_auto_dj(self, enabled):
        if enabled:
            return self.start_auto_dj()

        self.stop_auto_dj()
        return "Auto DJ disattivato: il brano attuale continua."

    def cmd_seek(self, seconds, deck=None):
        deck = self._deck_or_active(deck)
        track = self.deck_tracks[deck]

        if not track:
            return "Non c'è nessun brano su questo deck."

        if self.engine.transition:
            return "Durante una transizione non mi sposto: tra poco sì."

        if seconds == "drop":
            sections = analysis_of(track).get("sections") or []
            position = self.engine.get_position(deck)
            strong = [s for s in sections if s["moment"] == "drop"] or [
                s for s in sections if s["type"] == "high"
            ]
            if not strong:
                return "Non ho individuato una parte forte in questo brano."
            seconds = next(
                (s["start"] for s in strong if s["start"] > position + 2),
                strong[0]["start"]
            )

        if seconds >= self.engine.get_duration(deck):
            return "Il brano è più corto di così."

        self.engine.seek(deck, seconds)
        self.replan_mix()
        return f"Vado a {self.format_time(seconds)}."

    def cmd_loop(self, bars, deck=None):
        deck = self._deck_or_active(deck)

        if bars is None:
            self.engine.disable_loop(deck)
            return "Loop disattivato."

        if not self.deck_tracks[deck]:
            return "Non c'è nessun brano su questo deck."

        bars = min(self.engine.LOOP_BARS, key=lambda v: abs(v - bars))

        if not self.engine.set_loop(deck, bars, self.get_deck_bpm(deck)):
            return "Il brano è troppo corto per questo loop."

        size = f"{bars:g} battute" if bars > 1 else (
            "1 battuta" if bars == 1 else f"{bars * 4:g} beat"
        )
        return f"Loop di {size} sul Deck {'AB'[deck]}, a tempo."

    # ==================================================
    # SUONO
    # ==================================================

    @staticmethod
    def _adjust(current, op, value, step, low, high):
        """Nuovo valore percentuale a partire dall'operazione richiesta."""
        if op == "set":
            result = value
        elif op == "step":
            result = current + value * step
        elif op == "off":
            result = low
        else:
            result = 100
        return max(low, min(high, int(round(result))))

    def cmd_volume(self, op, value=None, deck=None):
        slider = (
            self.master_volume if deck is None
            else (self.volume_a, self.volume_b)[deck]
        )
        new = self._adjust(slider.value(), op, value, 15, 0, 100)
        slider.setValue(new)
        name = "Volume" if deck is None else f"Volume Deck {'AB'[deck]}"
        return f"{name} al {new}%."

    def cmd_stem(self, stem, op, value=None, deck=None):
        deck = self._deck_or_active(deck)

        if not self.deck_stem_mode[deck]:
            return (
                "Il brano su questo deck non ha gli stem: prima va separato "
                "(scrivi «separa» più il titolo)."
            )

        panel = self.get_stem_panel(deck)

        if stem is None:
            panel.reset_controls()
            return "Tutti gli stem di nuovo attivi."

        name = STEM_TEXT[stem]
        slider = panel.sliders[stem]
        mute = panel.mute_checks[stem]

        if op == "solo":
            for other, check in panel.solo_checks.items():
                check.setChecked(other == stem)
            mute.setChecked(False)
            return f"Solo {name}."

        if op == "off":
            panel.solo_checks[stem].setChecked(False)
            mute.setChecked(True)
            return f"Tolgo {name}."

        # Se un altro stem è in solo, questo non si sentirebbe.
        for check in panel.solo_checks.values():
            check.setChecked(False)

        mute.setChecked(False)

        if op in ("set", "step"):
            new = self._adjust(slider.value(), op, value, 25, 0, 150)
            slider.setValue(new)
            return f"Porto {name} al {new}%."

        slider.setValue(100)
        return f"Rimetto {name}."

    def cmd_effect(self, effect, op, value=None, deck=None):
        deck = self._deck_or_active(deck)
        name = EFFECT_TEXT[effect]
        active = self.engine.effects[deck][effect]

        if op in ("off", "reset"):
            self.engine.set_effect(deck, effect, False)
            return f"{name} disattivato."

        current = (
            self.engine.effect_amounts[deck][effect] * 100 if active else 50
        )
        new = 50 if op == "on" else self._adjust(
            current, op, value, 20, 0, 100
        )
        self.engine.set_effect_amount(deck, effect, new / 100)
        self.engine.set_effect(deck, effect, new > 0)
        return f"{name} al {new}% sul Deck {'AB'[deck]}."

    def cmd_eq(self, band, op, value=None, deck=None):
        deck = self._deck_or_active(deck)

        if band is None:
            self.engine.reset_eq(deck)
            return "Equalizzatore azzerato."

        current = self.engine.eq[deck][band] * 100
        new = self._adjust(current, op, value, 30, 0, 160)
        self.engine.set_eq(deck, band, new / 100)
        return f"{BAND_TEXT[band]} al {new}%."

    def cmd_speed(self, op, value=None):
        deck = self.active_deck

        if self.engine.transition:
            return "Sto mixando: cambio velocità appena finisco."

        rate = 1.0 if op == "reset" else (
            self.engine.playback_rates[deck] + 0.03 * value
        )
        self.engine.set_rate(deck, max(0.9, min(1.1, rate)))
        self.replan_mix()
        bpm = self.get_deck_bpm(deck) * self.engine.playback_rates[deck]
        return f"Ora siamo a {bpm:.0f} BPM."

    # ==================================================
    # PREFERENZE DEL DJ
    # ==================================================

    def _reconsider(self):
        """Le preferenze sono cambiate: rivede il brano già prenotato."""
        if (
            self.auto_dj and self.next_track
            and not self.engine.transition and not self.mix_now
            and self.next_track["id"] not in self.smart_dj.queue
        ):
            self.engine.disarm()
            self.next_track = None

    def cmd_evening(self, rising):
        """La serata cresce, oppure tiene l'energia richiesta."""
        self.evening_for_now = False
        self._set_choice(self.evening_combo, int(rising))
        self.settings.setValue("serata", int(rising))
        self.smart_dj.rising = bool(rising)
        self._reconsider()

        if rising:
            return (
                "Serata che cresce: salgo di energia un brano alla volta, "
                "senza sbalzi."
            )
        return (
            "Energia costante: resto intorno a "
            f"{self.smart_dj.energy_target * 100:.0f}/100."
        )

    def cmd_energy(self, value=None, step=None):
        if value is None:
            value = self.smart_dj.energy_target + 0.2 * step

        self.smart_dj.set_energy(value)
        # Chi chiede un'energia precisa la vuole da subito e fissa, ma solo
        # per stavolta: alla prossima apertura torna la scelta salvata.
        grew = self.smart_dj.rising

        if grew:
            self.smart_dj.rising = False
            self.evening_for_now = True
            self.evening_combo.blockSignals(True)
            self.evening_combo.setCurrentIndex(
                self.evening_combo.findData(0)
            )
            self.evening_combo.blockSignals(False)

        self._reconsider()
        level = self.smart_dj.energy_target
        mood = (
            "tranquilla" if level < 0.35
            else "intermedia" if level < 0.65
            else "carica" if level < 0.9 else "al massimo"
        )
        text = f"Energia {mood} ({level * 100:.0f}/100)"

        if grew:
            text += ", fissa. Per risalire piano scrivi «serata che cresce»"

        if self.auto_dj:
            return text + ". Rivedo la scelta del prossimo brano."

        return text + ". Scrivi «prossima» o «avvia auto dj» per sentirla."

    def cmd_bpm(self, value):
        self.smart_dj.set_target_bpm(value)
        self._reconsider()
        return (
            "Nessun vincolo di BPM." if value is None
            else f"Cerco brani intorno ai {value} BPM."
        )

    def cmd_style(self, style, scope):
        if scope == "always":
            self.smart_dj.preferred_style = style
            self.smart_dj.next_style = None
        else:
            self.smart_dj.next_style = style

        if style is None:
            # "Scegli tu": decadono anche le richieste particolari.
            self.smart_dj.next_options = {}
            self.smart_dj.options.update(
                extras=(), order=None, bars=None, blend=None
            )

        self.replan_mix()

        if style is None:
            return "Va bene, scelgo io la tecnica per ogni transizione."

        when = "Da ora in poi" if scope == "always" else "Prossima transizione"
        text = f"{when}: {STYLES[style]}."
        plan = self.engine.armed

        if plan and not plan.get("layer") and plan["style"] != style:
            text += " Su questa però: " + plan["reason"]

        return text

    def _set_choice(self, combo, value):
        """Cambia un menu a tendina, che salva e applica la scelta."""
        combo.setCurrentIndex(combo.findData(value))

    def cmd_transition(
        self, scope, style=None, styles=None, blend=None, extras=None,
        order=None, bars=None, seconds=None, length=None, smooth=None,
        reset=False, now=False
    ):
        """
        Transizione descritta a parole: tecnica (o più tecniche tra cui
        scegliere), effetti in più, ordine degli stem, durata, carattere.
        """
        dj = self.smart_dj
        parts = []
        changes = {}

        if reset:
            changes.update(extras=(), order=None, bars=None, blend=None)
            dj.next_style = dj.preferred_style = None
            dj.next_options = {}
            self._set_choice(self.smooth_combo, 1)
            self._set_choice(self.length_combo, 1.0)
            parts.append("carattere e durata normali, la tecnica la scelgo io")

        if seconds:
            current = self.deck_tracks[self.active_deck]
            bpm = Grid(current).bpm if analysis_of(current) else 120.0
            bars = seconds * bpm / 240.0

        if bars:
            bars = min((4, 8, 16, 32, 64), key=lambda v: abs(v - bars))
            changes["bars"] = bars
            parts.append(f"{bars} battute")

        if smooth is not None:
            before = dj.options["smooth"]
            # "più morbide" ed "energiche": un passo o tutto il percorso.
            level = max(0, min(2, before + smooth))

            if level == before and smooth in (-1, 1) and length is None:
                # Già al massimo: agisce sulla durata.
                length = smooth

            changes["smooth"] = level
            parts.append(("energica", "normale", "morbida")[level])

        if length is not None:
            factor = 2.0 if length > 0 else 0.5
            before = dj.options["length"]
            value = max(0.5, min(2.0, before * factor))
            changes["length"] = value
            changes.setdefault("bars", None)
            parts.append(
                {0.5: "corta", 1.0: "di durata normale", 2.0: "lunga"}[value]
            )

        if order:
            changes["order"] = order
            style = "stem_swap"
            parts.append("prima " + ", poi ".join(
                STEM_TEXT[name] for name in order
            ))
        if extras:
            changes["extras"] = tuple(extras)
        if blend:
            changes["blend"] = blend

        if style:
            text = STYLES[style].split(" (")[0].lower()
            if blend:
                text += " + " + STYLES[blend].split(" (")[0].lower()
            parts.insert(0, text)
        if extras:
            parts.insert(1 if style else 0, "con " + " e ".join(
                EXTRAS[item] for item in extras
            ))

        if scope == "next":
            if style:
                dj.next_style = style
            if styles:
                dj.next_style = None
                changes["styles"] = set(styles)
            dj.next_options.update(changes)
        else:
            # Durata e carattere sono anche nella scheda Auto DJ.
            if "smooth" in changes:
                self._set_choice(self.smooth_combo, changes.pop("smooth"))
            if "length" in changes:
                self._set_choice(self.length_combo, changes.pop("length"))
            if styles:
                self.choose_styles(set(styles))
            dj.options.update(changes)
            if style:
                dj.preferred_style = style

        if styles:
            if set(styles) == set(STYLES):
                parts.insert(0, "uso tutte le transizioni")
            elif set(styles) == set(DEFAULT_STYLES):
                parts.insert(0, "uso quelle consigliate")
            else:
                names = [STYLES[x].split(" (")[0].lower() for x in styles]
                parts.insert(0, "scelgo tra " + ", ".join(names))

        if now:
            return self.mix_next()

        self.replan_mix()
        when = "Da ora in poi" if scope == "always" else "Prossima transizione"
        text = f"{when}: {', '.join(parts)}."
        plan = self.engine.armed

        if plan and not plan.get("layer"):
            text += " " + dj.explain_transition(plan)

        return text

    # ==================================================
    # PLAYLIST
    # ==================================================

    def cmd_playlist_play(self, playlist=None, when="now"):
        return self.use_playlist(playlist, when)

    def cmd_playlist_create(self, name, parent=None, track_ids=()):
        created = self.library.create_playlist(name, parent)

        if not created:
            return f"Esiste già una playlist «{name}»."

        added = self.library.add_to_playlist(created, track_ids)
        self.refresh_library(select=created)
        inside = f" dentro {self.source_text(parent)}" if parent else ""
        text = f"Ho creato la playlist «{name}»{inside}"

        if added:
            return text + f" con {added} brani."

        return text + (
            f". Per riempirla scrivi «aggiungi TITOLO alla playlist {name}» "
            "o trascinaci i brani nella Libreria."
        )

    def _playlist_items(self, track_ids):
        """Senza titoli si parla del brano che sta suonando."""
        if track_ids:
            return list(track_ids)

        track = self.deck_tracks[self.active_deck]
        return [track["id"]] if track else []

    def _titles(self, ids):
        names = [f"«{self.library.get_track(i)['title']}»" for i in ids]
        return ", ".join(names[:4]) + (
            f" e altri {len(names) - 4}" if len(names) > 4 else ""
        )

    def cmd_playlist_add(self, playlist, track_ids=()):
        ids = self._playlist_items(track_ids)

        if not ids:
            return "Quale brano devo aggiungere? Scrivi il titolo."

        added = self.library.add_to_playlist(playlist, ids)
        self.refresh_library()
        name = self.source_text(playlist)

        if not added:
            return f"{self._titles(ids)}: già in {name}."

        return f"Aggiunto a {name}: {self._titles(ids)}."

    def cmd_playlist_remove(self, playlist, track_ids=()):
        ids = self._playlist_items(track_ids)

        if not ids:
            return "Quale brano devo togliere? Scrivi il titolo."

        removed = sum(
            self.library.remove_from_playlist(item, ids)
            for item in self.library.playlist_family(playlist)
        )
        self.refresh_library()
        name = self.source_text(playlist)
        return (
            f"Tolto da {name}: {self._titles(ids)}." if removed
            else f"{self._titles(ids)}: non è in {name}."
        )

    def _info_playlists(self, ids=None):
        if ids:
            tracks = self.library.playlist_tracks(ids[0])
            name = self.source_text(ids[0])

            if not tracks:
                return f"{name} è vuota."

            return f"In {name} ci sono {len(tracks)} brani:\n" + "\n".join(
                f"• {t['title']} - {t['artist']}" for t in tracks[:25]
            ) + (f"\n…e altri {len(tracks) - 25}." if len(tracks) > 25 else "")

        if not self.library.playlists:
            return (
                "Non hai ancora playlist. Scrivi «crea una playlist» e il "
                "nome, oppure usa il pulsante NUOVA nella Libreria."
            )

        lines = [
            f"• {self.library.playlist_path(item)} "
            f"({len(self.library.playlist_tracks(item))} brani)"
            for item in self.library.playlists
        ]
        return (
            "Le tue playlist:\n" + "\n".join(lines)
            + f"\nAdesso scelgo da {self.source_text()}."
        )

    def cmd_allow_style(self, style, enabled):
        check = self.style_checks[style]
        name = STYLES[style].split(" (")[0]

        if check.isChecked() == enabled:
            return f"{name}: era già " + (
                "tra le transizioni che uso." if enabled
                else "fuori dalle transizioni che uso."
            )

        # La casella aggiorna e salva le impostazioni.
        check.setChecked(enabled)
        return (
            f"{name}: d'ora in poi " + (
                "la uso anche nell'Auto DJ." if enabled
                else "non la scelgo più."
            )
            + " Trovi tutte le scelte nella scheda Auto DJ."
        )

    def cmd_exit_target(self, step):
        target = self.smart_dj.exit_target + 0.17 * step
        self.smart_dj.exit_target = max(0.35, min(0.88, target))
        self.replan_mix()
        return (
            f"Ora esco a circa {self.smart_dj.exit_target * 100:.0f}% di "
            "ogni brano."
        )

    def cmd_repeats(self, allow):
        if allow:
            self.smart_dj.reset_history()
            self.done.clear()
            self.out_of_tracks = False
            self.refresh_setlist()
            return "Ho azzerato i brani suonati: posso riproporre tutto."

        return (
            "Non ripeto un brano già suonato, a meno che lo chieda tu o lo "
            "spunti di nuovo in libreria."
        )

    # ==================================================
    # MASHUP E LIBRERIA
    # ==================================================

    def cmd_mashup(self, base=None, vocal=None, later=False, free=False):
        return self.start_mashup(
            self.library.get_track(base) if base else None,
            self.library.get_track(vocal) if vocal else None,
            later, free
        )

    def cmd_auto_mashup(self):
        return self.start_auto_mashup()

    def cmd_mashup_off(self):
        self.disable_mashup()
        return "Mashup disattivato, il brano torna completo."

    def cmd_analyze(self):
        tracks = self.library.get_unanalyzed_tracks()

        if not tracks:
            return "È già tutto analizzato."

        self.analyze_library()
        return f"Analizzo {len(tracks)} brani, ti avviso quando ho finito."

    def cmd_separate(self, track_id=None):
        track = (
            self._pick(track_id) if track_id
            else self.deck_tracks[self.active_deck]
        )

        if not track:
            return "Quale brano devo separare? Scrivi «separa» e il titolo."

        if self.library.has_stems(track["id"]):
            return f"«{track['title']}» ha già gli stem."

        if not Path(track["path"]).is_file():
            return f"Non trovo il file di «{track['title']}» sul disco."

        self.separate_track(track)
        return (
            f"Separo «{track['title']}» in voce, batteria, basso e "
            "strumenti. Può richiedere qualche minuto: l'avanzamento è in "
            "basso."
        )

    # ==================================================
    # MODELLO AI
    # ==================================================

    def tracks_for_ai(self):
        """Brani pronti, una volta sola quelli presenti in più copie."""
        songs = {}

        for track in self.library.get_playable_tracks():
            if analysis_of(track):
                songs.setdefault(self.smart_dj._song(track), track)
        return list(songs.values())

    def best_after(self, track, tracks, count=6):
        """I brani che si legano meglio a questo, senza copie."""
        name = self.smart_dj._song(track)
        others = {
            self.smart_dj._song(t): t for t in tracks
            if self.smart_dj._song(t) != name
        }.values()

        def order(other):
            kind, value = self.smart_dj.link(track, other)
            return kind != "sync", -value

        return sorted(others, key=order)[:count]

    def facts_for_ai(self, message, fallback):
        """
        Conti e confronti già fatti: un modello piccolo sbaglia a cercare
        massimi e legami in un elenco lungo.
        """
        tracks = self.tracks_for_ai()

        if not tracks:
            return []

        bpm = lambda t: analysis_of(t)["bpm"]
        energy = self.smart_dj.energy_of
        show = lambda items: ", ".join(
            f"{short_title(t['title'])} ({bpm(t):.0f} BPM, energia {energy(t) * 100:.0f})"
            for t in items
        )
        fast = sorted(tracks, key=bpm)
        wild = sorted(tracks, key=energy)
        artists = Counter(
            name.strip() for t in tracks
            for name in re.split(r"[,/]", t["artist"])
            if name.strip() and name.strip() != "Sconosciuto"
        )
        lines = [
            f"Brani pronti: {len(tracks)}.",
            "Più veloci: " + show(fast[:-4:-1]) + ".",
            "Più lenti: " + show(fast[:3]) + ".",
            "Più energici: " + show(wild[:-5:-1]) + ".",
            "Più calmi: " + show(wild[:4]) + ".",
            "Generi (numero di brani): " + ", ".join(
                f"{name} {count}"
                for name, count in self.genre_counts().most_common()
            ) + ". L'Auto DJ sceglie fra: " + self.genres_text() + ".",
            "Artisti con più brani: " + ", ".join(
                f"{name} {count}" for name, count in artists.most_common(12)
            ) + "."
        ]
        kinds = {
            "sync": "si sovrappongono bene a tempo",
            "ride": "si legano con un cambio graduale di tempo",
            None: "tempi lontani, serve uno stacco"
        }
        current = self.deck_tracks[self.active_deck]

        if current and analysis_of(current):
            lines.append(
                f"Si legano meglio dopo «{current['title']}»: "
                + show(self.best_after(current, tracks)) + "."
            )

        for genre in named_genres(message)[:2]:
            group = [t for t in wild if t.get("genre") == genre]
            if group:
                lines.append(
                    f"{genre}, i più calmi: {show(group[:4])}; i più "
                    f"energici: {show(group[:-5:-1])}."
                )

        named = [
            t for t in map(
                self.library.get_track,
                self.chat._named_ids(normalise(message))
            ) if t and analysis_of(t)
        ][:4]

        if named:
            lines.append("Brani nominati: " + show(named) + ".")

        # Le copie dello stesso brano non sono una coppia.
        songs = list({self.smart_dj._song(t): t for t in named}.values())

        if len(songs) == 1 and songs[0] is not current:
            lines.append(
                f"Stanno meglio con «{songs[0]['title']}»: "
                + show(self.best_after(songs[0], tracks)) + "."
            )

        for first, second in zip(songs, songs[1:]):
            lines.append(
                f"«{first['title']}» e «{second['title']}»: "
                f"{kinds[self.smart_dj.link(first, second)[0]]}."
            )

        for action in fallback:
            if action[0] == "say":
                lines.append("Dato dall'app: " + action[1][:300])
            if action[:2] == ("do", "info") and (
                action[2]["topic"] not in ("library", "now")
            ) and not (
                # Il consiglio dell'app non guarda il genere chiesto.
                action[2]["topic"] == "next" and named_genres(message)
            ):
                lines.append(
                    "Dato dall'app: "
                    + self.cmd_info(**action[2])[:500]
                )

        return lines

    def describe_for_ai(self, message="", fallback=()):
        """Situazione attuale, da dare al modello insieme al messaggio."""
        following = self.next_track["title"] if self.next_track else "nessuno"
        lines = [
            "SITUAZIONE ADESSO",
            self._info_now(),
            f"Prossimo brano: {following}. {self._info_queue()}",
            f"Energia richiesta: {self.smart_dj.energy_target * 100:.0f}/100."
            f" Auto DJ {'attivo' if self.auto_dj else 'spento'}.",
            "Playlist da cui scegli: " + self.source_text() + ". Playlist "
            "esistenti: " + (", ".join(
                item["name"] for item in self.library.playlists.values()
            ) or "nessuna") + ".",
            "Transizioni: carattere " + (
                "energico", "normale", "morbido"
            )[self.smart_dj.options["smooth"]] + ".",
            *self.note_for_ai(),
            *([
                "Il messaggio chiede un parere o è un commento: \"commands\" "
                "resta vuoto. Se proponi un brano chiedi se metterlo."
            ] if self.chat.only_talk else []),
            "DATI GIÀ CALCOLATI (veri: per confronti e consigli usa questi)",
            *self.facts_for_ai(message, fallback)
        ]
        # L'elenco sta prima: non cambia e il modello non lo rilegge ogni
        # volta, quindi risponde più in fretta.
        songs = ["LIBRERIA (titolo | artista | genere | BPM | energia 0-100)"]
        tracks = self.tracks_for_ai()

        for track in tracks[:80]:
            songs.append(
                f"{short_title(track['title'])} | {track['artist']} | "
                f"{track.get('genre') or '?'} | "
                f"{analysis_of(track)['bpm']:.0f} | "
                f"{self.smart_dj.energy_of(track) * 100:.0f}"
            )

        if len(tracks) > 80:
            songs.append(f"(e altri {len(tracks) - 80} brani non elencati)")

        return "\n".join(songs + [""] + lines)

    # ==================================================
    # DOMANDE
    # ==================================================

    def cmd_info(self, topic, ids=None):
        return getattr(self, "_info_" + topic)(ids)

    def _info_now(self, ids=None):
        lines = []

        for deck in (0, 1):
            track = self.deck_tracks[deck]

            if not track or not self.engine.playing[deck]:
                continue

            info = analysis_of(track)
            text = f"«{track['title']}» di {track['artist']}"

            if info:
                bpm = Grid(track).bpm * self.engine.playback_rates[deck]
                text += f", {bpm:.0f} BPM in {info.get('key')}"

            lines.append(text)

        if not lines:
            return "Adesso non suona niente. Scrivi «metti musica» e parto."

        return "Sta suonando " + " insieme a ".join(lines) + "."

    def _info_next(self, ids=None):
        if self.next_track:
            plan = self.engine.armed
            text = "Il prossimo è " + self.smart_dj.explain_choice(
                self.deck_tracks[self.active_deck], self.next_track
            )
            if plan and not plan.get("layer"):
                text += " " + self._info_transition()
            return text

        if self.smart_dj.queue:
            return self._info_queue()

        current = self.deck_tracks[self.active_deck]
        following = self.smart_dj.choose_next(current, self.candidates())

        if not following:
            return "Non ho altri brani analizzati tra cui scegliere."

        return "Ti consiglierei " + self.smart_dj.explain_choice(
            current, following
        ) + f" Scrivi «metti {following['title']}» se ti va."

    def _info_why(self, ids=None):
        current = self.deck_tracks[self.active_deck]
        plan = self.smart_dj.last_transition_plan

        if current and plan and plan["track_id"] == current["id"]:
            before = self.library.get_track(plan["from_id"])
            return (
                f"Dopo «{before['title']}» ho messo "
                + self.smart_dj.explain_choice(before, current)
                + " " + plan["reason"]
            )

        return self._info_next()

    def _info_transition(self, ids=None):
        status = self.engine.get_transition_status()
        plan = status["plan"]

        if not plan or plan.get("layer"):
            return "Non ho transizioni in programma al momento."

        text = self.smart_dj.explain_transition(plan)

        if status["active"]:
            return "La sto facendo adesso: " + text

        wait = (
            plan["start_time"] - self.engine.get_position(plan["outgoing"])
        )
        return f"Transizione tra {self.format_time(wait)}: {text}"

    def _info_time(self, ids=None):
        deck = self.active_deck

        if not self.engine.playing[deck]:
            return "Adesso non suona niente."

        left = self.engine.get_duration(deck) - self.engine.get_position(deck)
        text = f"Mancano {self.format_time(left)} alla fine del brano."
        plan = self.engine.armed

        if plan and not plan.get("layer"):
            wait = plan["start_time"] - self.engine.get_position(deck)
            text += f" Inizio a mixare tra {self.format_time(wait)}."

        return text

    def _info_queue(self, ids=None):
        titles = [
            self.library.get_track(item)["title"]
            for item in self.smart_dj.queue if self.library.get_track(item)
        ]

        if not titles:
            return "La coda è vuota: scelgo io in base al momento."

        return "In coda: " + ", ".join(f"«{t}»" for t in titles) + "."

    def _info_library(self, ids=None):
        tracks = (
            [self.library.get_track(item) for item in ids]
            if ids else self.library.get_all_tracks()
        )

        if not tracks:
            return "La libreria è vuota: importa qualche brano."

        lines = []

        for track in tracks[:25]:
            info = analysis_of(track)
            detail = f" ({info['bpm']:.0f} BPM)" if info else ""
            lines.append(f"• {track['title']} - {track['artist']}{detail}")

        if len(tracks) > 25:
            lines.append(f"…e altri {len(tracks) - 25}.")

        return f"Ho {len(tracks)} brani:\n" + "\n".join(lines)
