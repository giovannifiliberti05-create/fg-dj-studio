import ctypes
import re
import sys
import time
import threading
import traceback
import html

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
    QSplashScreen, QVBoxLayout, QWidget
)

import theme

from aggiornamenti import UpdateControls, mark_running
from audio_engine import AudioEngine
from console_ui import APP_NAME, ASSETS, ConsoleUI, app_icon
from console_widgets import SORT_ROLE, TrackItem
from dj_memory import DJMemory
from set_tools import SetTools
from sistema import MAC
from analysis_process import AnalysisCancelled, AnalysisProcess
from music_library import MusicLibrary
from live_show import LiveShow
from mix_history import MixHistory
from setlists import Setlists
from smart_dj import Grid, SmartDJ
from ai_brain import Brain, BrainError
from ai_chat import AIChat
from dj_commands import ChatCommands
from genre_controls import GenreControls
from harmony import read_notes
from percorsi import DATA_DIR, INSTALLED
from playlists import PlaylistControls
from versione import VERSION
from transitions import (
    BLENDS, DEFAULT_STYLES, SHOWS, STEM_ONLY, STYLE_HINTS, STYLES
)
from stem_folder import StemFolder
from stem_separator import SeparationCancelled, StemSeparator


# Importando più brani di così l'analisi non aspetta gli stem: i brani sono
# subito mixabili e gli stem arrivano poco a poco.
MAX_AUTO_IMPORT = 5


class AnalysisWorker(QThread):
    # id del brano, analisi (None se annullata o fallita), errore
    finished_track = Signal(str, object, str)

    def __init__(self, process, track, stems):
        super().__init__()
        self.process = process
        self.track = track
        self.stems = stems

    def run(self):
        track_id = self.track["id"]

        try:
            result = self.process.analyze(self.track["path"], self.stems)
            self.finished_track.emit(track_id, result, "")
        except AnalysisCancelled:
            self.finished_track.emit(track_id, None, "")
        except Exception as error:
            self.finished_track.emit(
                track_id, None, str(error) or "errore sconosciuto"
            )


class LoadWorker(QThread):
    """Legge un brano dal disco mentre la musica continua a suonare."""

    ready = Signal(int, object, object, str)

    def __init__(self, engine, token, track, stems, vocal_shift=0.0):
        super().__init__()
        self.engine = engine
        self.token = token
        self.track = track
        self.stems = stems
        self.vocal_shift = vocal_shift

    def run(self):
        try:
            prepared = self.engine.prepare(
                self.track["path"], self.stems, self.vocal_shift
            )
            self.ready.emit(self.token, self.track, prepared, "")
        except Exception as error:
            self.ready.emit(self.token, self.track, None, str(error))


class StemWorker(QThread):
    progress = Signal(str, int)
    # id del brano, stem (None se annullata o fallita), errore
    finished_separation = Signal(str, object, str)

    def __init__(self, track, folder):
        super().__init__()
        self.track = dict(track)
        self.separator = StemSeparator(folder)

    def run(self):
        track_id = self.track["id"]

        try:
            stems = self.separator.separate(
                self.track["path"], track_id,
                lambda percent: self.progress.emit(track_id, percent)
            )
            self.finished_separation.emit(track_id, stems, "")
        except SeparationCancelled:
            self.finished_separation.emit(track_id, None, "")
        except Exception as error:
            self.finished_separation.emit(
                track_id, None, str(error) or "errore sconosciuto"
            )


class MainWindow(
    ConsoleUI, UpdateControls, GenreControls, PlaylistControls, Setlists, SetTools, LiveShow,
    MixHistory, StemFolder, ChatCommands, QMainWindow
):
    # Dai thread del modello AI all'interfaccia.
    ai_checked = Signal()
    ai_answered = Signal(int, str, object, object)
    # Note suonate dai brani analizzati con una versione precedente.
    notes_ready = Signal(object)

    def __init__(self):
        super().__init__()

        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.resize(1550, 950)
        self.setMinimumSize(1080, 700)

        self.library = MusicLibrary()
        self.smart_dj = SmartDJ()
        # Voti, gusti e ordini: restano anche dopo la chiusura.
        self.memory = DJMemory()
        self.smart_dj.memory = self.memory
        self.setup_live_show()
        self.setup_set_tools()
        self.chat = AIChat(self.smart_dj)
        self.brain = Brain()
        # Numero dell'ultima domanda: le risposte superate si ignorano.
        self.ai_request = 0
        self.settings = QSettings(
            str(DATA_DIR / "impostazioni.ini"), QSettings.Format.IniFormat
        )
        self.setup_stem_folder()
        self.engine = AudioEngine(
            output=str(self.settings.value("uscita_audio", "") or "") or None
        )

        self.deck_tracks = [None, None]
        self.deck_stem_mode = [False, False]
        self.active_deck = 0

        self.auto_dj = False
        self.auto_mashup = False

        # Brano già caricato sull'altro deck, in attesa del mix.
        self.next_track = None
        # Cambio richiesto dall'utente: parte appena il brano è pronto.
        self.mix_now = False

        # Mashup in corso: (deck base, id base, deck voce, id voce).
        self.layer = None

        # Analisi: una alla volta, le altre aspettano in coda.
        self.analysis_process = AnalysisProcess()
        self.analysis_worker = None
        self.analysis_queue = []
        self.analysis_done = []
        self.analysis_failed = set()

        # Separazioni: una alla volta, le altre aspettano in coda.
        self.stem_worker = None
        self.stem_queue = []
        # Non riprova da solo un brano che ha già dato errore.
        self.stem_failed = set()

        # Caricamenti in corso: numero -> (thread, funzione da chiamare).
        self.load_workers = {}
        self.load_counter = 0
        # Ultimo caricamento valido per ciascun deck.
        self.deck_tokens = [None, None]

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_interface)
        self.timer.start(100)

        # Playlist da cui sceglie l'Auto DJ (None = tutta la libreria) e
        # playlist successiva.
        stored = str(self.settings.value("playlist_auto_dj", "") or "")
        self.source = stored if stored in self.library.playlists else None
        self.out_of_tracks = False
        # Generi fra cui sceglie l'Auto DJ (None = tutti).
        self.genres = None
        self.load_ticks()
        self.load_setlists()
        self.source_after = None

        self.build_interface()
        self.refresh_library()
        self.report_startup()

        self.ai_checked.connect(self.update_ai_label)
        self.ai_answered.connect(self.on_ai_answer)
        self.check_ai()
        self.notes_ready.connect(self.on_notes_ready)
        self.read_missing_notes()
        self.setup_updates()

    def read_missing_notes(self):
        missing = self.library.tracks_without_notes()

        if not missing:
            return

        def work():
            found = {}

            for track_id, paths in missing:
                try:
                    found[track_id] = read_notes(paths)
                except (OSError, RuntimeError, ValueError):
                    # File non leggibile: resta il nome della tonalità.
                    continue

            self.notes_ready.emit(found)

        self._in_background(work)

    def on_notes_ready(self, found):
        if found:
            self.library.update_notes(found)
            self.replan_mix()

    # ---------------------------------------------------------
    # INTERFACCIA
    # ---------------------------------------------------------

    def build_auto_dj_page(self):
        """Impostazioni dell'Auto DJ: quali transizioni può scegliere."""
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(15, 15, 15, 15)
        root.setSpacing(12)

        title = QLabel("TRANSIZIONI DELL'AUTO DJ")
        title.setObjectName("sectionTitle")
        description = QLabel(
            "Scegli quali transizioni può usare da solo. In chat puoi sempre "
            "chiederne una qualsiasi, anche se qui è spenta."
        )
        description.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(description)

        choices = QHBoxLayout()
        choices.setSpacing(12)
        self.smooth_combo = self.build_choice(
            choices, "Carattere", "carattere", (
                ("Morbide", 2), ("Normali", 1), ("Energiche", 0)
            )
        )
        self.length_combo = self.build_choice(
            choices, "Durata", "durata", (
                ("Normale", 1.0), ("Lunga", 2.0), ("Corta", 0.5)
            )
        )
        self.creative_combo = self.build_choice(
            choices, "Fantasia", "fantasia", (
                ("Da spettacolo", 2), ("Creativa", 1), ("Pulita", 0)
            )
        )
        choices.addStretch()
        root.addLayout(choices)
        genres = QHBoxLayout()
        # Vero se l'energia costante vale solo per stasera.
        self.evening_for_now = False
        self.evening_combo = self.build_choice(
            genres, "Serata", "serata", (
                ("Che cresce", 1), ("Energia costante", 0)
            )
        )
        genres.addWidget(self.genre_button())
        genres.addStretch()
        root.addLayout(genres)
        creative_note = QLabel(
            "La fantasia decide quanto il DJ rimonta i brani: voci "
            "tagliuzzate, rullate, finti drop, rewind e piccoli tocchi alla "
            "fine delle frasi mentre un brano suona. La serata che cresce "
            "parte più tranquilla e sale un brano alla volta."
        )
        creative_note.setObjectName("artistName")
        creative_note.setWordWrap(True)
        root.addWidget(creative_note)

        # Si salvano quelle spente: una tecnica aggiunta in futuro parte
        # accesa.
        stored = self.settings.value("transizioni_spente", None)
        disabled = (
            set(STYLES) - DEFAULT_STYLES if stored is None
            else set(str(stored).split("|"))
        )
        self.style_checks = {}

        for group_title, styles in (
            ("PASSAGGI IN PIÙ FASI - SERVONO GLI STEM", list(SHOWS)),
            ("I BRANI SUONANO INSIEME - TEMPI SIMILI",
             [s for s in STYLES if s in BLENDS and s not in SHOWS]),
            ("CAMBIO NETTO O SEMPLICE - QUALSIASI TEMPO",
             [s for s in STYLES if s not in BLENDS and s not in SHOWS])
        ):
            group = QGroupBox(group_title)
            grid = QGridLayout(group)
            grid.setHorizontalSpacing(24)
            grid.setVerticalSpacing(12)

            for index, style in enumerate(styles):
                check = QCheckBox(STYLES[style].split(" (")[0])
                check.setObjectName("styleCheck")
                check.setChecked(style not in disabled)
                check.toggled.connect(self.on_styles_changed)
                self.style_checks[style] = check

                hint = QLabel(STYLE_HINTS[style])
                hint.setObjectName("artistName")
                hint.setWordWrap(True)
                hint.setContentsMargins(26, 0, 0, 0)

                cell = QVBoxLayout()
                cell.setSpacing(2)
                cell.addWidget(check)
                cell.addWidget(hint)
                cell.addStretch()
                grid.addLayout(cell, index // 2, index % 2)

            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            root.addWidget(group)

        buttons = QHBoxLayout()

        for text, chosen in (
            ("CONSIGLIATE", DEFAULT_STYLES), ("TUTTE", frozenset(STYLES))
        ):
            button = QPushButton(text)
            button.clicked.connect(
                lambda checked=False, styles=chosen: self.choose_styles(styles)
            )
            buttons.addWidget(button)

        buttons.addStretch()
        root.addLayout(buttons)

        self.style_note = QLabel()
        self.style_note.setObjectName("styleNote")
        self.style_note.setWordWrap(True)
        root.addWidget(self.style_note)
        root.addStretch()

        self.apply_character()
        self.apply_styles()
        return page

    def build_choice(self, layout, text, key, options):
        """Menu a tendina salvato nelle impostazioni; il primo è quello
        iniziale."""
        combo = QComboBox()

        for name, value in options:
            combo.addItem(name, value)

        try:
            stored = float(self.settings.value(key, options[0][1]))
        except (TypeError, ValueError):
            stored = options[0][1]

        combo.setCurrentIndex(max(0, combo.findData(
            type(options[0][1])(stored)
        )))
        combo.currentIndexChanged.connect(
            lambda _: self.on_character_changed()
        )
        layout.addWidget(QLabel(text))
        layout.addWidget(combo)
        return combo

    def apply_character(self):
        self.smart_dj.options.update(
            smooth=self.smooth_combo.currentData(),
            length=self.length_combo.currentData(),
            creative=self.creative_combo.currentData()
        )
        self.smart_dj.rising = bool(self.evening_combo.currentData())

    def on_character_changed(self):
        self.apply_character()
        self.apply_styles()
        self.settings.setValue("carattere", self.smooth_combo.currentData())
        self.settings.setValue("durata", self.length_combo.currentData())
        self.settings.setValue("fantasia", self.creative_combo.currentData())

        if self.evening_combo.currentData() or not self.evening_for_now:
            self.evening_for_now = False
            self.settings.setValue(
                "serata", self.evening_combo.currentData()
            )

        self.replan_mix()

    def choose_styles(self, styles):
        for style, check in self.style_checks.items():
            check.blockSignals(True)
            check.setChecked(style in styles)
            check.blockSignals(False)

        self.on_styles_changed()

    def apply_styles(self):
        """Passa la scelta all'Auto DJ e ne spiega le conseguenze."""
        chosen = {
            style for style, check in self.style_checks.items()
            if check.isChecked()
        }
        self.smart_dj.allowed_styles = chosen

        if not chosen:
            note = "Nessuna transizione scelta: uso quelle consigliate."
        elif chosen == {"acapella_out"}:
            note = (
                "L'acapella richiede gli stem e un punto cantato: quando mancano "
                "userò comunque un'altra tecnica."
            )
        elif chosen <= set(BLENDS):
            note = (
                "Hai scelto solo transizioni per tempi simili: tra brani con "
                "tempi troppo diversi userò comunque l'echo out."
            )
        elif chosen <= set(BLENDS) | {"acapella_out", "tempo_ride"}:
            note = (
                "Tra alcuni brani con tempi troppo diversi userò comunque "
                "l'echo out."
            )
        elif chosen <= set(STEM_ONLY):
            note = "Senza gli stem userò comunque una tecnica più semplice."
        else:
            note = f"Transizioni attive: {len(chosen)} su {len(STYLES)}."

        if self.smart_dj.options["smooth"] == 2:
            note += (
                " Con carattere morbido stacchi come taglio secco, spinback "
                "e drop li uso di rado."
            )

        self.style_note.setText(note)

    def on_styles_changed(self):
        self.apply_styles()
        self.settings.setValue("transizioni_spente", "|".join(
            style for style, check in self.style_checks.items()
            if not check.isChecked()
        ))
        # La scelta fatta qui sostituisce un "fai sempre..." detto in chat.
        self.smart_dj.preferred_style = None
        self.replan_mix()

    # ---------------------------------------------------------
    # LOOP MANUALI
    # ---------------------------------------------------------

    def get_deck_bpm(self, deck):
        track = self.deck_tracks[deck]

        if not track:
            return 120.0

        analysis = track.get("analysis") or {}
        bpm = analysis.get("bpm")

        try:
            bpm = float(bpm)
            if 40 <= bpm <= 240:
                return bpm
        except (TypeError, ValueError):
            pass

        return 120.0

    def set_manual_loop(self, bars, deck=None):
        deck = self.active_deck if deck is None else deck

        if not self.deck_tracks[deck]:
            self.say("Carica prima un brano in quel deck.")
        elif not self.engine.set_loop(deck, bars, self.get_deck_bpm(deck)):
            self.say("Il brano è troppo corto per questo loop.")

        self.update_console()

    def disable_manual_loop(self, deck=None):
        self.engine.disable_loop(self.active_deck if deck is None else deck)
        self.update_console()

    def get_stem_panel(self, deck):
        return self.stem_panel_a if deck == 0 else self.stem_panel_b

    def set_stem_profile(self, deck, enabled_stems):
        self.get_stem_panel(deck).set_profile(enabled_stems)

    # ---------------------------------------------------------
    # LIBRERIA
    # ---------------------------------------------------------

    def refresh_library(self, select=None):
        """
        Aggiorna playlist ed elenco senza perdere ricerca, selezione e
        posizione. "select": playlist da aprire.
        """
        self.smart_dj.set_library(self.library.get_all_tracks())
        self.refresh_playlists(select)
        selected = self.selected_track()
        marked = set(self.selected_track_ids())
        bar = self.track_list.verticalScrollBar()
        position = bar.value()

        self.search_library(self.search_input.text())

        for row in range(self.track_list.count()):
            item = self.track_list.item(row)
            if selected and (
                self.track_list.track_id(item) == selected["id"]
            ):
                self.track_list.setCurrentItem(item)
                break

        for row in range(self.track_list.count()):
            item = self.track_list.item(row)
            if self.track_list.track_id(item) in marked:
                item.setSelected(True)

        bar.setValue(position)
        self.refresh_set_page()

    def report_startup(self):
        if self.engine.stream_error:
            self.say(
                "Non riesco ad aprire l'uscita audio: "
                + self.engine.stream_error
            )

        output = self.engine.output

        if output and output.current and output.wanted not in (None, output.current):
            self.on_output("moved", output.name_of(output.current))

        missing = [
            t for t in self.library.get_all_tracks()
            if not self.library.is_playable(t)
            and not self.library.stems_offline(t["id"])
        ]
        self.report_stem_folder()
        outdated = self.library.get_unanalyzed_tracks()

        if missing:
            self.say(
                f"{len(missing)} brani non si trovano più sul disco: "
                "reimportali dalla scheda Libreria."
            )

        if any(not order["hidden"] for order in self.memory.orders):
            self.say(self._info_orders())

        if outdated:
            self.say(
                f"{len(outdated)} brani vanno ancora analizzati: lo faccio "
                "ora in sottofondo."
            )

            for track in outdated:
                self.auto_analyze(track)

        self.queue_missing_stems()

    def add_track_to_list(self, track):
        analysis = track.get("analysis") or {}
        track_id = track["id"]

        if self.is_separating(track_id):
            state = "stem..."
        elif track_id in self.stem_queue:
            state = "stem in coda"
        elif self.is_analyzing(track_id):
            state = "analisi..."
        elif track_id in self.analysis_queue:
            state = "in coda"
        elif not self.library.is_playable(track):
            state = "file perso"
        elif not analysis:
            state = "da analizzare"
        else:
            state = "pronto" if self.library.has_stems(track_id) else (
                "senza stem"
            )

        bpm = analysis.get("bpm")
        length = track.get("duration") or analysis.get("duration") or 0
        energy = self.smart_dj.energy_of(track) if analysis else None
        item = TrackItem([
            track.get("title", "Sconosciuto"),
            track.get("artist", "Artista sconosciuto"),
            f"{float(bpm):.0f}" if bpm else "",
            self.short_key(analysis.get("key")),
            self.format_time(length),
            "" if energy is None else f"{energy * 100:.0f}",
            "", state, track.get("genre", "")
        ])
        item.setData(0, Qt.ItemDataRole.UserRole, track_id)

        for column, value in (
            (2, float(bpm or 0)), (4, float(length)),
            (5, -1.0 if energy is None else energy)
        ):
            item.setData(column, SORT_ROLE, value)
            item.setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)

        item.setForeground(8, QColor(theme.MUTED))
        item.setTextAlignment(3, Qt.AlignmentFlag.AlignCenter)
        item.setToolTip(0, item.text(0))
        item.setForeground(7, QColor(
            theme.GREEN if state == "pronto" else theme.AMBER
        ))
        return item

    @staticmethod
    def short_key(key):
        """"A minor" diventa "Am", "C major" "C"."""
        name, _, mode = str(key or "").partition(" ")
        return name + ("m" if mode.startswith("min") else "")

    def search_library(self, query):
        tracks = (
            self.library.search(query)
            if query else self.library.get_all_tracks()
        )
        playlist = self.current_playlist()

        if playlist:
            # Nell'ordine in cui sono stati messi nella playlist.
            found = {track["id"] for track in tracks}
            tracks = [
                track for track in self.library.playlist_tracks(playlist)
                if track["id"] in found
            ]

        self.track_list.clear()
        # refresh_links mette le spunte: fino ad allora nessun segnale.
        self.track_list.addTopLevelItems(
            [self.add_track_to_list(track) for track in tracks]
        )
        self.refresh_links()

    def refresh_links(self):
        """
        Colonna «dopo questo»: come ogni brano si lega a quello che suona.
        """
        current = self.deck_tracks[self.active_deck]
        known = bool(current and current.get("analysis"))
        loaded = {
            track["id"]: deck
            for deck, track in enumerate(self.deck_tracks) if track
        }

        played = self.played_ids(self.library.get_all_tracks())
        places = {
            track_id: place for place, track_id in enumerate(
                dict.fromkeys(self.smart_dj.queue + self.smart_dj.setlist), 1
            )
        }
        # Le spunte le cambia il programma, non l'utente.
        self.track_list.blockSignals(True)
        items = [
            self.track_list.item(row)
            for row in range(self.track_list.count())
        ]

        for item in items:
            track = self.library.get_track(self.track_list.track_id(item))
            deck = loaded.get(track["id"]) if track else None
            text, color, order = "", theme.MUTED, 4
            place = places.get(track["id"]) if track else None
            done = bool(track) and track["id"] in played
            item.setCheckState(0, (
                Qt.CheckState.Checked if track and self.is_ticked(track["id"])
                else Qt.CheckState.Unchecked
            ))

            if place:
                text = f"{place}° in scaletta"
                color, order = theme.BRIGHT, -1 + place / 10000
            elif deck is not None:
                text = f"nel deck {'AB'[deck]}"
                color, order = theme.BRIGHT, 3
            elif done:
                text, order = "✓ già suonato", 5
            elif known and track and track.get("analysis"):
                kind = self.smart_dj.link(current, track)[0]
                text, color, order = {
                    "sync": ("● insieme", theme.GREEN, 0),
                    "ride": ("◐ graduale", theme.AMBER, 1),
                    None: ("○ stacco", theme.MUTED, 2)
                }[kind]

            item.setText(6, text)
            item.setData(6, SORT_ROLE, order)
            item.setForeground(6, QColor(color))
            item.setForeground(0, QColor(
                theme.BRIGHT if deck is not None
                else theme.WHITE if place or item.checkState(0)
                == Qt.CheckState.Checked else theme.MUTED
            ))

        self.track_list.blockSignals(False)
        self.track_list.viewport().update()
        self.refresh_ticks()

    def selected_track(self):
        item = self.track_list.currentItem()

        if not item:
            return None

        return self.library.get_track(self.track_list.track_id(item))

    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Seleziona brani",
            "",
            "Audio (*.mp3 *.wav *.flac *.ogg *.m4a)"
        )

        if not files:
            return

        added = self.library.add_files(files)
        self.library.add_to_playlist(
            self.current_playlist(), [track["id"] for track in added]
        )
        self.refresh_library()
        self.say(f"Importati {len(added)} file.")
        self.prepare_imported(added)

    def import_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Seleziona cartella musicale"
        )

        if not folder:
            return

        added = self.library.add_folder(folder)
        self.library.add_to_playlist(
            self.current_playlist(), [track["id"] for track in added]
        )
        self.refresh_library()
        self.say(f"Cartella importata: {len(added)} brani.")
        self.prepare_imported(added)

    def load_selected(self, deck):
        track = self.selected_track()

        if not track:
            QMessageBox.warning(
                self, "Selezione mancante",
                "Seleziona prima un brano dalla libreria."
            )
            return

        self.load_track(deck, track)

    def load_track(self, deck, track, then=None, vocal_shift=0.0):
        """
        Carica un brano (con gli stem, se ci sono) senza bloccare la
        musica. "then" viene chiamata quando il deck è pronto.
        """
        if not self.library.is_playable(track):
            self.say(
                f"Non trovo il file di «{track.get('title')}» sul disco."
            )
            return False

        self.deck_tokens[deck] = self.start_loading(
            track, self.on_track_loaded, then, vocal_shift
        )
        self.status_label.setText(
            f"● CARICO NEL DECK {'AB'[deck]}: {track.get('title', '')}"
        )
        return True

    def start_loading(self, track, ready, then=None, vocal_shift=0.0):
        """Legge un brano in sottofondo; restituisce il suo numero."""
        self.load_counter += 1
        token = self.load_counter
        worker = LoadWorker(
            self.engine, token, track,
            self.library.get_stems(track["id"]), vocal_shift
        )
        self.load_workers[token] = (worker, then)
        worker.ready.connect(ready)
        worker.start()
        return token

    def on_track_loaded(self, token, track, prepared, error):
        worker, then = self.load_workers.pop(token)
        worker.wait()

        # Nel frattempo è stato chiesto un altro brano per lo stesso deck.
        if token not in self.deck_tokens:
            return

        deck = self.deck_tokens.index(token)
        self.deck_tokens[deck] = None

        if error:
            if self.next_track and self.next_track["id"] == track["id"]:
                self.next_track = None
                self.mix_now = False
                self.auto_dj = False
            elif self.resume_auto:
                # La voce del mashup non si legge: avanti con il set.
                self.resume_auto = False
                self.auto_dj = True
            self.say(f"Non riesco a caricare «{track['title']}»: {error}")
            # Un formato che non so leggere diventa suonabile con gli stem.
            self.auto_separate(track)
            return

        grid = Grid(track).as_dict() if track.get("analysis") else None
        self.engine.attach(deck, prepared, grid)

        self.deck_tracks[deck] = track
        self.deck_stem_mode[deck] = prepared["stems"] is not None

        if prepared.get("voice") is not None:
            self.smart_dj.voices[track["id"]] = prepared["voice"]

        panel = self.deck_a if deck == 0 else self.deck_b
        panel.set_track(track, self.deck_stem_mode[deck])
        panel.waveform.set_envelope(
            prepared["envelope"], prepared["duration"]
        )
        self.waves.set_detail(deck, prepared["detail"])
        self.refresh_links()
        self.get_stem_panel(deck).reset_controls()
        self.status_label.setText(f"● PRONTO NEL DECK {'AB'[deck]}")

        if not self.deck_stem_mode[deck]:
            if self.library.has_stems(track["id"]):
                # Finiti proprio mentre il brano veniva caricato.
                self.upgrade_decks(track["id"])
                self.auto_analyze(track, first=True)
            else:
                self.prepare_track(track, first=True)
        else:
            self.auto_analyze(track, first=True)

        if then:
            then()

    def play_deck(self, deck):
        if not self.deck_tracks[deck]:
            QMessageBox.information(
                self, "Deck vuoto",
                "Carica prima un brano."
            )
            return

        self.stop_trial()
        started = False

        # Se l'altro deck è fermo il crossfader segue chi suona.
        if not self.engine.playing[1 - deck]:
            started = not self.engine.playing[deck] and (
                self.engine.get_position(deck) < 1.0
            )
            self.engine.set_crossfader(deck)
            self.active_deck = deck
            self.mark_played(self.deck_tracks[deck])

        self.engine.play(deck)
        self.refresh_setlist()

        if started:
            self.check_orders("play", track=self.deck_tracks[deck])

    def pause_deck(self, deck):
        self.engine.pause(deck)

    def stop_deck(self, deck):
        self.engine.stop(deck)

    # ---------------------------------------------------------
    # ANALISI
    # ---------------------------------------------------------

    def analyze_library(self):
        tracks = self.library.get_unanalyzed_tracks()

        if not tracks:
            QMessageBox.information(
                self, "Analisi",
                "Tutti i brani risultano già analizzati."
            )
            return

        # Chiesta dall'utente: riprova anche i brani che avevano fallito.
        self.analysis_failed.clear()

        for track in tracks:
            self.auto_analyze(track)

    def is_analyzing(self, track_id):
        return bool(
            self.analysis_worker
            and self.analysis_worker.track["id"] == track_id
        )

    def is_preparing(self, track_id):
        """Vero se il brano aspetta ancora gli stem o l'analisi."""
        return (
            track_id in self.stem_queue or track_id in self.analysis_queue
            or self.is_separating(track_id) or self.is_analyzing(track_id)
        )

    def auto_analyze(self, track, first=False):
        """Mette in coda l'analisi, se serve. Vero se il brano la aspetta."""
        track_id = track["id"]

        if self.is_analyzing(track_id):
            return True

        if (
            track_id in self.analysis_failed
            or not self.library.needs_analysis(track)
            or not self.library.is_playable(track)
        ):
            return False

        if track_id in self.analysis_queue:
            if not first:
                return True
            self.analysis_queue.remove(track_id)

        self.analysis_queue.insert(
            0 if first else len(self.analysis_queue), track_id
        )

        if not self.start_next_analysis():
            self.update_analysis_progress()

        return True

    def start_next_analysis(self):
        """Avvia la prossima analisi in coda, se non ce n'è una."""
        if self.analysis_worker:
            return False

        while self.analysis_queue:
            track = self.library.get_track(self.analysis_queue.pop(0))

            if not track or not self.library.needs_analysis(track):
                continue

            # Con gli stem l'analisi è più precisa e riconosce la voce.
            self.analysis_worker = AnalysisWorker(
                self.analysis_process, track,
                self.library.get_stems(track["id"])
            )
            self.analysis_worker.finished_track.connect(
                self.on_track_analyzed
            )
            self.analysis_worker.start()
            self.update_analysis_progress()
            self.refresh_library()
            return True

        return False

    def update_analysis_progress(self):
        self.analysis_progress.setVisible(self.analysis_worker is not None)

        if self.analysis_worker:
            done = len(self.analysis_done)
            total = done + 1 + len(self.analysis_queue)
            title = self.progress_title(self.analysis_worker.track["title"])
            self.analysis_progress.setRange(0, total)
            self.analysis_progress.setValue(done)
            self.analysis_progress.setFormat(
                f"Analizzo {title}" + (
                    f"  {done + 1} di {total}" if total > 1 else ""
                )
            )

    def progress_title(self, title):
        """Titolo accorciato per le barre di avanzamento."""
        short = self.stem_progress.fontMetrics().elidedText(
            title, Qt.TextElideMode.ElideRight, 165
        )
        # Il carattere invisibile evita che "%p" venga preso per un codice.
        return short.replace("%", "%\u200b")

    def on_track_analyzed(self, track_id, analysis, error):
        self.analysis_worker.wait()
        self.analysis_worker = None
        track = self.library.get_track(track_id)

        if analysis is not None and track:
            self.library.update_analysis(track_id, analysis)
            self.analysis_done.append(track)
            self.refresh_decks_analysis(track)
        elif error:
            self.analysis_failed.add(track_id)
            self.say(
                f"Non riesco ad analizzare «{(track or {}).get('title', '')}»"
                f": {error}"
            )

        # Gli stem sono arrivati mentre analizzavo il brano originale.
        if track and analysis is not None:
            self.auto_analyze(track)

        if self.analysis_worker or self.start_next_analysis():
            return

        self.analysis_process.finish()
        self.update_analysis_progress()
        self.refresh_library()
        ready, self.analysis_done = self.analysis_done, []

        if len(ready) == 1:
            info = ready[0]["analysis"]
            self.say(
                f"«{ready[0]['title']}» è pronto: {info['bpm']:.0f} BPM, "
                f"{info['key']}. Ora posso mixarlo a tempo."
            )
        elif ready:
            self.say(
                f"Analisi completata: {len(ready)} brani pronti da mixare "
                "a tempo."
            )

    def refresh_decks_analysis(self, track):
        """Usa subito la nuova analisi se il brano è già su un deck."""
        for deck, panel in ((0, self.deck_a), (1, self.deck_b)):
            loaded = self.deck_tracks[deck]

            if not loaded or loaded["id"] != track["id"]:
                continue

            self.deck_tracks[deck] = track
            self.engine.set_grid(deck, Grid(track).as_dict())
            panel.set_track(track, self.deck_stem_mode[deck])

            if self.next_track and self.next_track["id"] == track["id"]:
                self.next_track = track

            self.replan_mix()

    # ---------------------------------------------------------
    # DEMUCS E STEM
    # ---------------------------------------------------------

    def separate_selected_track(self):
        self.separate_track(self.selected_track())

    def separate_track(self, track):
        """Separazione chiesta dall'utente: passa davanti alla coda."""
        if not track:
            QMessageBox.warning(
                self, "Selezione mancante",
                "Seleziona un brano dalla libreria."
            )
            return

        if self.library.has_stems(track["id"]):
            QMessageBox.information(
                self, "Stem disponibili",
                "Questo brano è già stato separato."
            )
            return

        if not Path(track["path"]).is_file():
            self.say(f"Non trovo il file di «{track['title']}» sul disco.")
            return

        self.stem_failed.discard(track["id"])
        self.queue_stems(track, first=True)

    def is_separating(self, track_id):
        return bool(
            self.stem_worker and self.stem_worker.track["id"] == track_id
        )

    def on_auto_stems_changed(self, enabled):
        self.settings.setValue("stem_automatici", enabled)

        if enabled:
            for track in self.deck_tracks:
                if track:
                    self.auto_separate(track, first=True)
            self.queue_missing_stems()
        else:
            # Quella già partita arriva alla fine; gli altri brani si
            # analizzano senza stem.
            waiting, self.stem_queue = self.stem_queue, []

            for track_id in waiting:
                track = self.library.get_track(track_id)
                if track:
                    self.auto_analyze(track)

            self.update_stem_progress()
            self.refresh_library()

    def auto_separate(self, track, first=False):
        """
        Mette in coda un brano se la separazione automatica è attiva.
        Vero se il brano aspetta gli stem.
        """
        if self.is_separating(track["id"]):
            return True

        if (
            self.auto_stems_check.isChecked()
            and track["id"] not in self.stem_failed
            and not self.library.has_stems(track["id"])
            and Path(track["path"]).is_file()
            and self.stems_possible(track["id"])
        ):
            self.queue_stems(track, first)

        return (
            self.is_separating(track["id"]) or track["id"] in self.stem_queue
        )

    def prepare_track(self, track, first=False):
        """Stem e poi analisi; senza stem si analizza subito."""
        if not self.auto_separate(track, first):
            self.auto_analyze(track, first)

    def prepare_imported(self, tracks):
        missing = [
            t for t in tracks if not self.library.has_stems(t["id"])
        ]

        if (
            self.auto_stems_check.isChecked()
            and len(missing) > MAX_AUTO_IMPORT
        ):
            for track in tracks:
                self.auto_analyze(track)
            self.queue_missing_stems()
            return

        for track in tracks:
            self.prepare_track(track)

        if any(self.is_preparing(t["id"]) for t in tracks):
            self.say(
                "Li preparo in sottofondo, puoi già suonare: l'avanzamento è "
                "in alto."
            )

    def queue_missing_stems(self):
        """
        Separa in sottofondo tutti i brani che non hanno gli stem: senza,
        le transizioni in più fasi non si possono fare.
        """
        if not self.auto_stems_check.isChecked():
            return

        missing = [
            t for t in self.library.get_all_tracks()
            if not self.library.has_stems(t["id"])
            and t["id"] not in self.stem_failed
            and self.library.is_playable(t)
            and self.stems_possible(t["id"])
        ]

        for track in missing:
            self.queue_stems(track)

        if missing:
            minutes = max(2, round(1.5 * len(missing)))
            self.say(
                f"{len(missing)} brani sono senza stem: li separo in "
                f"sottofondo, circa {minutes} minuti in tutto. Intanto puoi "
                "suonare: finché mancano, uso transizioni più semplici."
            )

    def queue_stems(self, track, first=False):
        track_id = track["id"]

        if self.is_separating(track_id):
            return

        if track_id in self.stem_queue:
            if not first:
                return
            self.stem_queue.remove(track_id)

        self.stem_queue.insert(0 if first else len(self.stem_queue), track_id)

        if not self.start_next_stems():
            self.update_stem_progress()
            self.refresh_library()

    def start_next_stems(self):
        """Avvia la prossima separazione in coda, se non ce n'è una."""
        if self.stem_worker or self.stem_mover:
            return False
        if self.start_move():
            return True
        if self.stem_queue and not self.stem_folder_ready():
            # Disco scollegato: si suona e si analizza senza stem.
            waiting, self.stem_queue = self.stem_queue, []
            self.report_stem_folder()

            for track in map(self.library.get_track, waiting):
                if track:
                    self.auto_analyze(track)

        while self.stem_queue:
            track = self.library.get_track(self.stem_queue.pop(0))

            if not track or self.library.has_stems(track["id"]):
                continue

            self.stem_worker = StemWorker(track, self.stem_root)
            self.stem_worker.progress.connect(self.on_stem_progress)
            self.stem_worker.finished_separation.connect(
                self.on_stems_separated
            )

            if StemSeparator.uses_gpu():
                # Demucs e il modello AI non stanno insieme nella memoria
                # video.
                self._in_background(self.brain.release)

            self.stem_worker.start()
            self.stem_progress.setRange(0, 100)
            self.stem_progress.setValue(0)
            self.update_stem_progress()
            self.refresh_library()
            return True

        return False

    def update_stem_progress(self):
        self.stem_progress.setVisible(
            bool(self.stem_worker or self.stem_mover)
        )

        if self.stem_mover:
            self.stem_progress.setFormat("Sposto gli stem: %p%")

        if self.stem_worker:
            title = self.progress_title(self.stem_worker.track["title"])
            waiting = len(self.stem_queue)
            self.stem_progress.setFormat(
                f"Stem di {title}: %p%"
                + (f"  (+{waiting})" if waiting else "")
            )

    def on_stem_progress(self, track_id, percent):
        if self.is_separating(track_id):
            self.stem_progress.setValue(percent)

    def on_stems_separated(self, track_id, stems, error):
        self.stem_worker.wait()
        self.stem_worker = None
        track = self.library.get_track(track_id)
        title = (track or {}).get("title", "")

        if stems and self.library.update_stems(track_id, stems):
            self.upgrade_decks(track_id)
        elif error:
            self.stem_failed.add(track_id)
            self.say(
                f"Non riesco a separare gli stem di «{title}»: {error}"
            )

        # Con l'analisi in arrivo basta il suo messaggio "è pronto".
        # Stem e analisi vuoti senza errore: separazione annullata.
        if track and (stems or error):
            if not self.auto_analyze(track) and stems:
                self.say(
                    f"Stem pronti per «{title}»: voce, batteria, basso e "
                    "strumenti."
                )

        if not self.start_next_stems():
            self.update_stem_progress()
            self.refresh_library()

    def upgrade_decks(self, track_id):
        """Passa agli stem un brano già caricato, anche mentre suona."""
        waiting = [
            deck for deck in (0, 1)
            if self.deck_tracks[deck]
            and self.deck_tracks[deck]["id"] == track_id
            and not self.deck_stem_mode[deck]
        ]
        stems = self.library.get_stems(track_id)

        if not waiting or not stems:
            return

        self.load_counter += 1
        worker = LoadWorker(
            self.engine, self.load_counter, self.deck_tracks[waiting[0]],
            stems
        )
        self.load_workers[self.load_counter] = (worker, None)
        worker.ready.connect(self.on_stems_loaded)
        worker.start()

    def on_stems_loaded(self, token, track, prepared, error):
        worker, _ = self.load_workers.pop(token)
        worker.wait()

        if error:
            self.say(f"Non riesco a leggere gli stem: {error}")
            return

        changed = False

        for deck in (0, 1):
            loaded = self.deck_tracks[deck]

            if (
                not loaded or loaded["id"] != track["id"]
                or self.deck_stem_mode[deck]
                or not self.engine.use_stems(deck, prepared)
            ):
                continue

            changed = True
            self.deck_stem_mode[deck] = True
            self.waves.set_detail(deck, prepared["detail"])
            panel = self.deck_a if deck == 0 else self.deck_b
            panel.set_track(self.library.get_track(track["id"]) or track, True)

        if changed:
            # Il mix già prenotato può ora sfruttare gli stem.
            self.replan_mix()

    def load_selected_stems(self, deck):
        track = self.selected_track()

        if not track or not self.library.has_stems(track["id"]):
            QMessageBox.warning(
                self, "Stem mancanti",
                "Seleziona un brano già separato con Demucs."
            )
            return

        self.load_track(deck, track)

    # ---------------------------------------------------------
    # MASHUP
    # ---------------------------------------------------------

    def configure_manual_mashup(self):
        """Il brano selezionato fa da base, l'AI sceglie la voce."""
        self.say(self.start_mashup(self.selected_track(), None))

    def start_mashup(self, base, vocal, later=False, free=False):
        """
        Voce di un brano sulla base di un altro: stesso tempo, stessa
        frase, tonalità corretta. Restituisce il messaggio per l'utente.

        later: la base entra al prossimo cambio, senza tagliare il brano.
        free: non importa quale dei due faccia da base.
        """
        tracks = [
            t for t in self.library.get_tracks_with_stems()
            if t.get("analysis")
        ]
        usable = {t["id"] for t in tracks}

        if len(tracks) < 2:
            return (
                "Per un mashup servono almeno due brani analizzati e "
                "separati in stem."
            )

        for track in (base, vocal):
            if track and track["id"] not in usable:
                return (
                    f"«{track['title']}» non ha ancora gli stem: "
                    "separalo e poi ci riprovo."
                )

        if self.engine.transition:
            return "Aspetta la fine di questa transizione e richiedimelo."

        playing = self.engine.playing[self.active_deck]
        current = self.deck_tracks[self.active_deck]

        if free and base and vocal and playing and current and (
            vocal["id"] == current["id"]
        ):
            base, vocal = vocal, base

        keep = bool(
            playing and current and self.deck_stem_mode[self.active_deck]
            and (base is None or base["id"] == current["id"])
            and not (vocal and vocal["id"] == current["id"])
        )

        if keep:
            base = current
        if base is None:
            others = [t for t in tracks if not vocal or t is not vocal]
            base = others[0] if vocal else (
                self.smart_dj.choose_next(None, tracks)
            )
        if vocal is None:
            vocal = self.smart_dj.best_mashup_partner(base, tracks)

        if playing and not keep and current and current.get("analysis"):
            # Prima la base entra con una transizione, senza tagli.
            return self.lead_to_mashup(base, vocal, later)

        plan = self.smart_dj.plan_mashup(base, vocal)

        if not plan["sync"]:
            return (
                f"«{vocal['title']}» e «{base['title']}» hanno tempi "
                "troppo diversi per suonare insieme. Provo volentieri con "
                "un'altra coppia."
            )

        # Finito il mashup il set continua da solo, se già lo faceva.
        self.resume_auto = self.resume_auto or self.auto_dj
        self.auto_dj = False
        self.auto_mashup = False
        self.next_track = None
        self.mix_now = False
        self.engine.disarm()

        base_deck = self.active_deck if keep else 0
        vocal_deck = 1 - base_deck

        if not keep:
            self.engine.stop_all()

        def begin():
            # Ricalcola il punto d'ingresso: la base intanto ha suonato.
            position = self.engine.get_position(base_deck)
            ready = self.smart_dj.plan_mashup(base, vocal, position)
            self.active_deck = base_deck
            self.set_stem_profile(base_deck, ("drums", "bass", "other"))
            self.set_stem_profile(vocal_deck, ("vocals",))

            if not keep:
                self.engine.set_crossfader(base_deck)
                self.engine.play(base_deck)

            self.engine.arm_transition(ready, base_deck, vocal_deck)

        def load_vocal():
            self.load_track(
                vocal_deck, vocal, begin, plan["vocal_shift"]
            )

        if keep:
            load_vocal()
        else:
            self.load_track(base_deck, base, load_vocal)

        shift = plan["vocal_shift"]
        return (
            f"Mashup in arrivo: voce di «{vocal['title']}» sulla base di "
            f"«{base['title']}» a {plan['bpm_a']:.0f} BPM"
            + (
                f", voce corretta di {shift:+.1f} semitoni"
                if abs(shift) >= 0.05 else ""
            )
            + ". La voce entra all'inizio della frase."
            + (" Poi riprende l'Auto DJ." if self.resume_auto else "")
        )

    def configure_auto_mashup(self):
        self.say(self.start_auto_mashup())

    def start_auto_mashup(self):
        """Remix continuo: Auto DJ con soli stem e intrecci più lunghi."""
        ready = [
            t for t in self.library.get_tracks_with_stems()
            if t.get("analysis")
        ]

        if len(ready) < 2:
            return (
                "Per il remix continuo servono almeno due brani analizzati "
                "e separati in stem."
            )

        self.auto_mashup = True
        self.auto_dj = False
        started = self.start_auto_dj()
        return "Remix continuo attivo. " + started

    def disable_mashup(self):
        self.auto_mashup = False
        self.layer = None
        layered = all(self.engine.playing) and not self.engine.transition

        if layered:
            self.engine.pause(1 - self.active_deck)
            self.engine.set_crossfader(self.active_deck)

        self.stem_panel_a.reset_controls()
        self.stem_panel_b.reset_controls()

        if layered or self.resume_auto:
            self.mashup_finished()

    # ---------------------------------------------------------
    # AUTO DJ
    # ---------------------------------------------------------

    def toggle_auto_dj(self):
        if self.auto_dj:
            self.stop_auto_dj()
        else:
            self.say(self.start_auto_dj())

    def start_auto_dj(self):
        """Avvia il set; se non suona niente sceglie lui il primo brano."""
        if self.auto_dj:
            return "L'Auto DJ è già attivo."

        if not self.engine.playing[self.active_deck]:
            other = 1 - self.active_deck
            if self.engine.playing[other]:
                self.active_deck = other

        self.resume_auto = False
        self.mashup_until = None
        deck = self.active_deck
        current = self.deck_tracks[deck]

        # Un mashup in corso torna al brano di base completo.
        if all(self.engine.playing) and not self.engine.transition:
            self.engine.pause(1 - deck)
            self.engine.set_crossfader(deck)
            self.get_stem_panel(deck).reset_controls()

        if current and not current.get("analysis"):
            if self.is_preparing(current["id"]):
                return (
                    f"Sto ancora preparando «{current['title']}»: "
                    "richiedimelo appena ti dico che è pronto."
                )
            return (
                f"«{current['title']}» non è analizzato: scrivi «analizza "
                "la libreria» e poi parto."
            )

        if current:
            self.auto_dj = True
            self.play_deck(deck)
            return "Auto DJ attivo: scelgo e mixo io i prossimi brani" + (
                f" da {self.source_text()}." if self.source else "."
            )

        if any(then for _, then in self.load_workers.values()):
            # Il brano appena chiesto si sta caricando: comincia da quello.
            self.auto_dj = True
            return "Auto DJ attivo: comincio con il brano che hai chiesto."

        first = self.smart_dj.choose_next(None, self.candidates())

        if not first and self.usable_tracks(self.source):
            return self.no_tracks_text()

        if not first and self.source:
            return (
                f"In {self.source_text()} non ci sono brani pronti: "
                "aggiungine qualcuno o scegli un'altra playlist."
            )

        if not first:
            if any(
                self.is_preparing(t["id"])
                for t in self.library.get_all_tracks()
            ):
                return (
                    "Sto ancora preparando i brani: richiedimelo appena ti "
                    "dico che sono pronti."
                )
            return (
                "Non ho brani analizzati da suonare. Importa della musica e "
                "scrivi «analizza la libreria»."
            )

        self.auto_dj = True
        self.load_track(deck, first, lambda: self.play_deck(deck))
        return "Auto DJ attivo. Comincio con " + (
            self.smart_dj.explain_choice(None, first)
        )

    def stop_auto_dj(self):
        self.auto_dj = False
        self.auto_mashup = False
        self.resume_auto = False
        self.mashup_until = None
        self.drop_mashup()
        self.mix_now = False
        self.next_track = None
        # Una transizione già partita arriva comunque alla fine.
        self.engine.disarm()
        self.status_label.setText("● AUTO DJ DISATTIVATO")

    def update_auto_dj(self):
        """Prepara in anticipo il brano successivo e prenota il mix."""
        if self.engine.transition or self.engine.armed:
            return

        deck = self.active_deck
        current = self.deck_tracks[deck]

        if not (self.auto_dj or self.mix_now) or not current:
            return

        if self.next_track:
            return

        if not self.engine.playing[deck]:
            finished = (
                self.engine.get_position(deck)
                >= self.engine.get_duration(deck) - 0.1
            )
            if not finished and not self.mix_now:
                return

        if self.out_of_tracks and not self.mix_now and (
            time.monotonic() - self.out_of_tracks < 1.0
        ):
            return

        self.advance_source()
        following = self.smart_dj.choose_next(current, self.candidates())

        if not following:
            # Resta acceso: appena arriva o si spunta un brano, riparte.
            if not self.out_of_tracks:
                self.say(self.no_tracks_text())
            self.mix_now = False
            self.out_of_tracks = time.monotonic()
            return

        self.out_of_tracks = False
        self.prepare_mix(self.with_bridge(current, following))

    def prepare_mix(self, track, style=None):
        """Carica il brano sull'altro deck, poi prenota la transizione."""
        if style:
            self.smart_dj.next_style = style

        self.engine.disarm()
        self.next_track = track
        other = 1 - self.active_deck
        loaded = self.deck_tracks[other]

        if (
            loaded and loaded["id"] == track["id"]
            and self.deck_tokens[other] is None
            and not self.engine.playing[other]
        ):
            self.arm_mix()
        else:
            self.load_track(other, track, self.arm_mix)

    def arm_mix(self, announce=True):
        """Progetta la transizione e la affida al motore audio."""
        deck, other = self.active_deck, 1 - self.active_deck
        current, following = self.deck_tracks[deck], self.next_track

        if not current or not following or self.engine.transition:
            return

        # Il brano corrente è già finito: si riparte senza mix.
        if not self.engine.playing[deck]:
            self.next_track = None
            self.mix_now = False
            self.engine.stop(deck)
            self.play_deck(other)
            return

        self.engine.disable_loop(deck)
        self.get_stem_panel(other).reset_controls()

        plan = self.smart_dj.plan_transition(
            current, following,
            position=self.engine.get_position(deck),
            stems=all(self.deck_stem_mode),
            remix=self.auto_mashup,
            immediate=self.mix_now,
            # Il mix prenotato parte quando il brano è tornato alla sua
            # velocità; quello immediato usa quella di adesso.
            rate=(
                self.engine.playback_rates[deck] if self.mix_now
                else self.engine.settled_rate(deck)
            )
        )
        self.engine.arm_transition(plan, deck, other)

        if self.mix_now:
            self.mix_now = False
        elif announce:
            self.say(
                "Prossimo: " + self.smart_dj.explain_choice(
                    current, following
                )
            )

    def replan_mix(self):
        """Dopo un cambio di preferenze ricalcola il mix già prenotato."""
        if self.engine.armed and self.next_track:
            self.engine.disarm()
            self.arm_mix(announce=False)

    def mix_next(self, track=None, style=None):
        """Cambia adesso, sulla prossima battuta. Restituisce un testo."""
        if self.engine.transition:
            return "Sto già mixando: dammi qualche secondo."

        deck = self.active_deck
        current = self.deck_tracks[deck]

        if not track and not self.next_track:
            self.advance_source()

        if not current or not self.engine.playing[deck]:
            track = track or self.smart_dj.choose_next(
                current, self.candidates()
            )

            if not track:
                return self.no_tracks_text()

            self.engine.disarm()
            self.next_track = None
            if not self.load_track(
                deck, track, lambda: self.play_deck(deck)
            ):
                return None
            return f"Parto con «{track['title']}»."

        track = track or self.next_track or self.smart_dj.choose_next(
            current, self.candidates()
        )

        if not track:
            return self.no_tracks_text()

        if track["id"] == current["id"]:
            return f"«{track['title']}» sta già suonando."

        self.drop_mashup(track["id"])

        # Un mashup in corso libera il secondo deck.
        if self.engine.playing[1 - deck]:
            self.engine.pause(1 - deck)
            self.engine.set_crossfader(deck)
            self.get_stem_panel(deck).reset_controls()
            self.layer = None
            self.mashup_finished()

        self.mix_now = True
        self.prepare_mix(track, style)
        return f"Mixo adesso «{track['title']}»."

    # ---------------------------------------------------------
    # USCITA AUDIO
    # ---------------------------------------------------------

    def fill_output_menu(self):
        """L'elenco si rifà a ogni apertura: i dispositivi cambiano."""
        menu, output = self.output_button.menu(), self.engine.output
        menu.clear()

        if not output:
            return

        def add(text, device_id, checked):
            action = menu.addAction(text.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(checked)
            action.triggered.connect(
                lambda _=False: self.choose_output(device_id)
            )

        current = output.name_of(output.current)
        add(
            "Automatica: segue il computer" + (
                f" ({current})" if current and not output.wanted else ""
            ), None, not output.wanted
        )
        menu.addSeparator()

        for device in output.devices:
            add(device.name, device.id, device.id == output.wanted)

        if output.wanted and not output.name_of(output.wanted):
            name = str(self.settings.value("uscita_audio_nome", "") or "")
            add(f"{name or 'Uscita scelta'} (non collegata)",
                output.wanted, True)

    def choose_output(self, device_id):
        output = self.engine.output
        name = output.name_of(device_id)

        if name or not device_id:
            self.settings.setValue("uscita_audio_nome", name)

        self.settings.setValue("uscita_audio", device_id or "")
        output.choose(device_id)

    def on_output(self, state, name):
        output = self.engine.output

        if state == "lost":
            self.say(
                "Non c'è più nessuna uscita audio: la musica è in pausa e "
                "riprende da sola appena ne colleghi una."
            )
        elif state == "error":
            self.say(
                f"Non riesco a usare «{name}»: forse la sta usando un altro "
                "programma. Intanto ne provo un'altra."
            )
        elif output.wanted and output.current != output.wanted:
            self.say(
                f"L'uscita che avevi scelto non è disponibile: suono su "
                f"«{name}» e ci torno quando la ricolleghi."
            )
        else:
            self.say(f"Il suono ora esce da «{name}».")

    def handle_engine_events(self):
        while self.engine.events:
            kind, plan = self.engine.events.popleft()

            if kind == "error":
                self.say("Errore del motore audio: " + str(plan))
                continue

            if kind == "output":
                self.on_output(plan["state"], plan["name"])
                continue

            if plan.get("layer"):
                if kind == "started":
                    self.mark_played(
                        self.deck_tracks[plan["incoming"]]
                    )
                    self.refresh_setlist()
                    self.status_label.setText("● MASHUP IN CORSO")
                    base, vocal = plan["outgoing"], plan["incoming"]
                    self.layer = (
                        base, self.deck_tracks[base]["id"],
                        vocal, self.deck_tracks[vocal]["id"]
                    )
                    self.mashup_started(base)
                continue

            if kind == "started":
                self.layer = None
                self.smart_dj.transition_started(plan)
                self.last_mix = plan
                self.set_history.append(plan)
                self.remember_mix(plan)
                self.show_vote()
                self.status_label.setText("● TRANSIZIONE IN CORSO")
                self.say(self.smart_dj.explain_transition(plan))

            elif kind == "completed":
                self.active_deck = plan["incoming"]
                self.next_track = None
                self.mark_played(
                    self.deck_tracks[self.active_deck]
                )
                self.status_label.setText(
                    "● IN RIPRODUZIONE: DECK " + "AB"[self.active_deck]
                )
                self.refresh_setlist()
                self.check_orders("mix", plan)
                self.check_orders(
                    "play", track=self.deck_tracks[self.active_deck]
                )

            elif kind == "cancelled":
                self.next_track = None

    def has_ended(self, deck):
        return (
            not self.engine.playing[deck]
            and self.engine.get_position(deck)
            >= self.engine.get_duration(deck) - 0.1
        )

    def update_mashup(self):
        """Finita la voce del mashup, il brano di base torna completo."""
        if not self.layer or self.engine.transition:
            return

        base, base_id, vocal, vocal_id = self.layer
        loaded = [t["id"] if t else None for t in self.deck_tracks]

        if loaded[base] != base_id or loaded[vocal] != vocal_id:
            self.layer = None
        elif self.has_ended(base):
            self.layer = None
            self.status_label.setText("● MASHUP TERMINATO")
            self.mashup_finished()
        elif self.has_ended(vocal) or self.fade_mashup(base, vocal):
            self.layer = None
            self.get_stem_panel(base).reset_controls()
            self.get_stem_panel(vocal).reset_controls()
            self.engine.set_crossfader(base)
            self.status_label.setText(
                f"● MASHUP FINITO: CONTINUA IL DECK {'AB'[base]}"
            )
            self.mashup_finished()

    # ---------------------------------------------------------
    # CHAT
    # ---------------------------------------------------------

    def say(self, text):
        """Messaggio del DJ in chat."""
        if not text:
            return

        self.chat.remember_reply(text)
        self.chat_output.append(
            "<b>AI DJ:</b> " + html.escape(str(text)).replace("\n", "<br>")
        )

    def send_chat(self, message=None):
        if message is None:
            message = self.chat_input.text().strip()
            self.chat_input.clear()

        if not message:
            return

        self.chat_output.append("<b>Tu:</b> " + html.escape(message))
        actions = self.chat.respond(
            message, self.library.get_all_tracks(), [
                (key, item["name"])
                for key, item in self.library.playlists.items()
            ]
        )

        # Una nuova frase rende superata la risposta ancora in arrivo.
        self.ai_request += 1
        self.update_ai_label()

        if not self.chat.sure:
            self.ask_ai(actions, message)
            return

        self.run_actions(actions)

    def run_actions(self, actions):
        for action in actions:
            try:
                if action[0] in ("say", "talk"):
                    self.say(action[1])
                else:
                    self.say(self.run_command(action[1], action[2]))
            except Exception as error:
                self.say(f"Qualcosa è andato storto: {error}")

    # ---------------------------------------------------------
    # MODELLO AI LOCALE
    # ---------------------------------------------------------

    def _in_background(self, work):
        def run():
            try:
                work()
            except RuntimeError:
                # Finestra chiusa mentre il modello rispondeva.
                pass

        threading.Thread(target=run, daemon=True).start()

    def check_ai(self):
        def work():
            self.brain.check()
            self.ai_checked.emit()
            self.brain.warm_up()
            self.ai_checked.emit()

        self._in_background(work)

    def update_ai_label(self):
        if self.brain.available:
            text = f"Modello AI attivo: {self.brain.model}"
        elif self.brain.model:
            text = (
                "Il modello AI si sta preparando (circa un minuto): "
                "intanto funzionano i comandi."
            )
        else:
            text = (
                "Modello AI non attivo: funzionano i comandi. Per "
                "conversare " + (
                    "apri «Installa chat AI», nella finestra da cui hai "
                    "copiato l'app" if MAC
                    else "apri «Installa chat AI» dal menu Start" if INSTALLED
                    else "esegui install_ai.bat"
                )
            )

        self.ai_label.setText(text)

    def ask_ai(self, fallback, message=""):
        """
        Risponde il modello; se non c'è si usano le azioni già pronte
        ("fallback") ricavate dalle regole.
        """
        if not self.brain.model:
            if self.brain.should_check():
                self.check_ai()
            self.run_actions(self.safe_fallback(fallback, False))
            return

        token = self.ai_request
        # Le regole ci hanno visto un comando: il modello ci ripensi, se
        # risponde solo a parole.
        action = not self.chat.question and any(
            a[0] == "do" and a[1] != "info" for a in fallback
        )
        history = list(self.chat.history)
        context = self.describe_for_ai(message, fallback)
        self.ai_label.setText(
            "Il DJ sta pensando..." if self.brain.ready else
            "Il DJ si sta svegliando: la prima risposta è più lenta..."
        )

        def work():
            try:
                reply, commands = self.brain.ask(
                    history, context, action=action
                )
            except BrainError:
                reply, commands = None, []
            self.ai_answered.emit(token, reply, commands, fallback)

        self._in_background(work)

    def on_ai_answer(self, token, reply, commands, fallback):
        if token != self.ai_request:
            return

        self.update_ai_label()

        actions = (
            [] if self.chat.only_talk
            else self.chat.commands_from_ai(commands, reply or "")
        )
        current = self.deck_tracks[self.active_deck]

        if current and self.engine.playing[self.active_deck]:
            # Rimettere il brano che già suona non serve a niente.
            again = ("do", "play_track", {"track_id": current["id"]})
            if len(actions) > 1 and again in actions:
                actions.remove(again)
                actions = [
                    ("do", "play_track", a[2]) if i == next((
                        n for n, b in enumerate(actions)
                        if b[1] == "queue_track"
                    ), None) else a for i, a in enumerate(actions)
                ]

        if not actions and not reply:
            self.run_actions(self.safe_fallback(fallback, reply is None))
            return

        if actions:
            # "Lo metto?" non ha senso se lo sta già facendo.
            reply = re.sub(
                r"\s*\b(te )?(lo|la|li|le) (metto|mixo|mando|preparo|faccio)"
                r"( io)?\s*\?\s*$", "", reply, flags=re.IGNORECASE
            ) or "Fatto!"

        self.say(reply)

        if commands and not actions and not self.chat.only_talk:
            self.say(
                "Questo però non sono riuscito a farlo: prova a dirmelo in "
                "un altro modo."
            )

        self.run_actions(actions)

    def safe_fallback(self, actions, failed):
        """
        Le azioni delle regole quando il modello non aiuta. A una domanda
        non si risponde mai toccando la musica.
        """
        if self.chat.question:
            actions = [
                a for a in actions if a[0] != "do" or a[1] == "info"
            ]
        if failed and not any(a[0] == "do" for a in actions):
            return [("say", (
                "Ci ho messo troppo a pensarci e mi sono perso. "
                "Me lo richiedi?"
            ))]
        return actions or [("say", (
            "Per rispondere a questa domanda mi serve il modello AI, che "
            "adesso non è attivo."
        ))]

    # ---------------------------------------------------------
    # AGGIORNAMENTO INTERFACCIA
    # ---------------------------------------------------------

    def update_interface(self):
        for deck, panel in (
            (0, self.deck_a),
            (1, self.deck_b)
        ):
            position = self.engine.get_position(deck)
            duration = self.engine.get_duration(deck)

            panel.time_label.setText(self.format_time(position))
            panel.remain_label.setText(
                "-" + self.format_time(duration - position)
            )
            panel.waveform.set_position(position, duration)

            is_playing = bool(self.engine.playing[deck])
            panel.set_playing(is_playing)

        self.handle_engine_events()
        self.update_mashup()
        self.update_auto_dj()
        self.update_live_show()
        self.update_set_tools()
        self.update_mixer_view()
        self.update_console()

    def update_mixer_view(self):
        status = self.engine.get_transition_status()

        if not self.crossfader.isSliderDown():
            self.crossfader.blockSignals(True)
            self.crossfader.setValue(int(round(self.engine.crossfader * 100)))
            self.crossfader.blockSignals(False)

        plan = status["plan"]

        if self.engine.monitor:
            text = "ANTEPRIMA in ascolto: la musica riprende dopo"
        elif not plan:
            text = "Nessuna transizione in programma"
        elif plan.get("layer"):
            text = "Mashup: la voce entra all'inizio della frase"
        elif status["active"]:
            text = (
                f"IN MIX: {STYLES[plan['style']]} "
                f"({status['progress'] * 100:.0f}%)"
            )
        else:
            following = self.library.get_track(plan["track_id"]) or {}
            wait = (
                plan["start_time"]
                - self.engine.get_position(plan["outgoing"])
            )
            text = (
                f"Prossimo: {following.get('title', '')} - "
                f"{STYLES[plan['style']]} tra {self.format_time(wait)}"
            )

        touch = self.touch_text()
        self.transition_label.setText(
            f"✦ {touch.capitalize()}  ·  {text}" if touch else text
        )

    @staticmethod
    def format_time(seconds):
        seconds = max(0, int(seconds or 0))
        minutes = seconds // 60
        remaining = seconds % 60
        return f"{minutes:02d}:{remaining:02d}"

    # ---------------------------------------------------------
    # CHIUSURA
    # ---------------------------------------------------------

    def closeEvent(self, event):
        self.timer.stop()
        self.brain.close()
        self.stem_queue.clear()
        self.analysis_queue.clear()
        self.analysis_process.cancel()

        if self.stem_worker:
            # Senza annullarla, la chiusura aspetterebbe minuti.
            self.stem_worker.separator.cancel()

        for worker in (
            self.analysis_worker,
            self.stem_worker,
            *[worker for worker, _ in self.load_workers.values()]
        ):
            if worker and worker.isRunning():
                worker.quit()
                worker.wait()

        self.close_stem_folder()

        try:
            self.engine.stop_all()
            self.engine.close()
        except Exception:
            pass

        event.accept()


def main():
    mark_running()

    if sys.platform == "win32":
        # Nella barra di Windows il logo dell'app, non quello di Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "FG.DJ.Studio"
        )

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())

    splash = QSplashScreen(QPixmap(str(ASSETS / "logo.png")).scaled(
        380, 380, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation
    ))
    splash.show()
    app.processEvents()

    window = MainWindow()
    window.show()
    splash.finish(window)

    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        input("Premi INVIO per uscire...")