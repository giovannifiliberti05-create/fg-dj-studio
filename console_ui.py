"""
La finestra di FG DJ STUDIO: barra, onde, due deck con il mixer al centro,
schede in basso e chat a destra.
"""

import time

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSlider, QSplitter, QTabWidget, QTextEdit, QVBoxLayout,
    QWidget
)

import theme

from sistema import MAC, STEM_WIDTH

from console_widgets import (
    DualWave, ElidedLabel, JogWheel, Knob, Meter, TrackTable, WaveformWidget,
    symbol
)


APP_NAME = "FG DJ STUDIO"
PROGRESS_WIDTH = 300
# Sotto questa altezza la finestra nasconde ciò che non è indispensabile.
COMPACT_HEIGHT = 860
ASSETS = Path(__file__).resolve().parent / "assets"
STEM_NAMES = ("vocals", "drums", "bass", "other")
STEM_LABELS = {
    "vocals": "VOCE", "drums": "BATTERIA", "bass": "BASSO",
    "other": "STRUMENTI"
}
LOOPS = ((0.5, "½"), (1, "1"), (2, "2"), (4, "4"), (8, "8"))
EQ = (("high", "ALTI"), ("mid", "MEDI"), ("bass", "BASSI"))


def app_icon():
    return QIcon(str(ASSETS / "logo.ico"))


def small_button(text, tip="", width=None, checkable=False):
    button = QPushButton(text)
    button.setObjectName("small")
    button.setToolTip(tip)
    button.setCheckable(checkable)
    if width:
        button.setFixedWidth(width)
    return button


def caption(text):
    label = QLabel(text)
    label.setObjectName("caption")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


class StemPanel(QWidget):
    """Voce, batteria, basso e strumenti: acceso/spento, volume, solo."""

    def __init__(self, deck, engine, parent=None):
        super().__init__(parent)
        self.deck = deck
        self.engine = engine
        self.sliders = {}
        self.mute_checks = {}
        self.solo_checks = {}

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(5)
        layout.setVerticalSpacing(4)

        for row, stem in enumerate(STEM_NAMES):
            # Premuto = muto.
            mute = QPushButton(STEM_LABELS[stem])
            mute.setObjectName("stemPad")
            mute.setCheckable(True)
            mute.setFixedWidth(STEM_WIDTH)
            mute.setToolTip("Accende o spegne questa parte del brano")

            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 150)
            slider.setValue(100)
            slider.setMinimumWidth(40)
            solo = small_button("S", "Solo questa parte", 24, True)

            slider.valueChanged.connect(
                lambda value, name=stem: engine.set_stem_volume(
                    deck, name, value / 100
                )
            )
            mute.toggled.connect(
                lambda on, name=stem: engine.set_stem_mute(deck, name, on)
            )
            solo.toggled.connect(
                lambda on, name=stem: engine.set_stem_solo(deck, name, on)
            )
            layout.addWidget(mute, row, 0)
            layout.addWidget(slider, row, 1)
            layout.addWidget(solo, row, 2)
            self.sliders[stem] = slider
            self.mute_checks[stem] = mute
            self.solo_checks[stem] = solo

        layout.setColumnStretch(1, 1)

    def _show(self, stem, muted=False):
        for control, value in (
            (self.sliders[stem], 100), (self.mute_checks[stem], muted),
            (self.solo_checks[stem], False)
        ):
            control.blockSignals(True)
            if isinstance(control, QSlider):
                control.setValue(value)
            else:
                control.setChecked(value)
            control.blockSignals(False)

    def reset_controls(self):
        self.engine.reset_stem_controls(self.deck)
        for stem in STEM_NAMES:
            self._show(stem)

    def set_profile(self, enabled_stems):
        self.engine.reset_stem_controls(self.deck)

        for stem in STEM_NAMES:
            enabled = stem in enabled_stems
            self.engine.set_stem_mix(
                self.deck, stem, enabled=enabled, volume=1.0
            )
            self._show(stem, not enabled)


class DeckPanel(QFrame):
    seekRequested = Signal(float)
    rateRequested = Signal(float)

    def __init__(self, deck, engine, parent=None):
        super().__init__(parent)
        self.deck = deck
        self.engine = engine
        letter = "AB"[deck]
        self.setObjectName("deck" + letter)
        # Il deck B è speculare, come su una console vera.
        way = QBoxLayout.Direction.LeftToRight if deck == 0 else (
            QBoxLayout.Direction.RightToLeft
        )
        side = Qt.AlignmentFlag.AlignLeft if deck == 0 else (
            Qt.AlignmentFlag.AlignRight
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        # ---- titolo, BPM, tempo ----
        head = QBoxLayout(way)
        head.setSpacing(9)
        badge = QLabel(letter)
        badge.setObjectName("deckLetter" + letter)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(28, 38)
        head.addWidget(badge)

        names = QVBoxLayout()
        names.setSpacing(0)
        self.track_label = ElidedLabel("Nessun brano caricato")
        self.track_label.setObjectName("trackName")
        self.artist_label = ElidedLabel("Scegline uno dalla libreria")
        self.artist_label.setObjectName("artistName")
        for label in (self.track_label, self.artist_label):
            label.setAlignment(side | Qt.AlignmentFlag.AlignVCenter)
            names.addWidget(label)
        head.addLayout(names, 1)

        numbers = QVBoxLayout()
        numbers.setSpacing(0)
        self.bpm_label = QLabel("---")
        self.bpm_label.setObjectName("bpm" if deck == 0 else "bpmB")
        self.key_label = QLabel("---")
        self.key_label.setObjectName("keyLabel")
        self.bpm_label.setMinimumWidth(66)
        for label in (self.bpm_label, self.key_label):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            numbers.addWidget(label)
        head.addLayout(numbers)

        clock = QVBoxLayout()
        clock.setSpacing(0)
        self.time_label = QLabel("00:00")
        self.remain_label = QLabel("-00:00")
        for label in (self.time_label, self.remain_label):
            label.setObjectName("timeLabel")
            label.setAlignment(Qt.AlignmentFlag.AlignRight)
            clock.addWidget(label)
        head.addLayout(clock)
        outer.addLayout(head)

        self.waveform = WaveformWidget(deck)
        self.waveform.seekRequested.connect(self.seekRequested.emit)
        outer.addWidget(self.waveform)

        # ---- stem, piatto, velocità ----
        body = QBoxLayout(way)
        body.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(5)
        self.stems = StemPanel(deck, engine)
        left.addWidget(self.stems)

        effects = QHBoxLayout()
        effects.setSpacing(5)
        self.echo_button = small_button("ECHO", "Eco a tempo", None, True)
        self.filter_button = small_button("FILTRO", "Filtro", None, True)
        self.reset_button = small_button(
            "AZZERA", "Rimette a posto le parti e gli effetti"
        )
        for button in (
            self.echo_button, self.filter_button, self.reset_button
        ):
            effects.addWidget(button)
        left.addLayout(effects)
        left.addStretch()
        body.addLayout(left, 3)

        self.vinyl = JogWheel(deck)
        body.addWidget(self.vinyl, 3)

        speed = QVBoxLayout()
        speed.setSpacing(3)
        self.tempo_label = caption("0.0%")
        self.tempo_label.setFixedWidth(42)
        self.tempo = QSlider(Qt.Orientation.Vertical)
        self.tempo.setRange(-100, 100)
        self.tempo.setMinimumHeight(70)
        self.tempo.setToolTip("Velocità, fino al 10% in più o in meno")
        self.tempo.valueChanged.connect(
            lambda value: self.rateRequested.emit(1.0 + value / 1000)
        )
        normal = small_button("0", "Velocità originale", 42)
        normal.clicked.connect(lambda: self.rateRequested.emit(1.0))
        speed.addWidget(self.tempo_label)
        speed.addWidget(self.tempo, 1, Qt.AlignmentFlag.AlignHCenter)
        speed.addWidget(normal)
        body.addLayout(speed)
        outer.addLayout(body, 1)

        # ---- trasporto e loop ----
        row = QBoxLayout(way)
        row.setSpacing(5)
        self.play_button = small_button("", "Suona", 50, True)
        self.pause_button = small_button("", "Pausa", 38)
        self.stop_button = small_button("", "Ferma e torna all'inizio", 38)
        for button, kind in (
            (self.play_button, "play"), (self.pause_button, "pause"),
            (self.stop_button, "stop")
        ):
            button.setIcon(symbol(kind))
            button.setIconSize(QSize(13, 13))
            row.addWidget(button)
        row.addStretch()
        row.addWidget(caption("LOOP"))
        self.loop_buttons = {}
        bars = QHBoxLayout()
        bars.setSpacing(4)

        for amount, text in LOOPS:
            button = small_button(
                text, f"Ripete {text} battut{'a' if amount <= 1 else 'e'}",
                29, True
            )
            self.loop_buttons[amount] = button
            bars.addWidget(button)

        self.loop_off_button = small_button("ESCI", "Esce dal loop", 42)
        bars.addWidget(self.loop_off_button)
        row.addLayout(bars)
        outer.addLayout(row)

    def sizeHint(self):
        return QSize(520, 292)

    def set_track(self, track, stem_mode=False):
        self.bpm = None

        if not track:
            self.track_label.setText("Nessun brano caricato")
            self.artist_label.setText("Scegline uno dalla libreria")
            self.bpm_label.setText("---")
            self.key_label.setText("---")
            self.waveform.set_envelope([], 0)
            return

        self.track_label.setText(track.get("title", "Sconosciuto"))
        self.artist_label.setText(
            track.get("artist", "Artista sconosciuto")
            + ("" if stem_mode else "  ·  senza stem")
        )
        analysis = track.get("analysis") or {}

        try:
            self.bpm = float(analysis["bpm"])
        except (KeyError, TypeError, ValueError):
            self.bpm = None

        self.key_label.setText(analysis.get("key") or "---")
        self.stems.setEnabled(stem_mode)
        self.refresh()

    bpm = None
    _lit = False

    def set_playing(self, playing):
        self.vinyl.set_playing(playing)
        self.play_button.setChecked(playing)

        if self.deck == 1 and playing != self._lit:
            # Acceso è bianco: il simbolo diventa scuro.
            self._lit = playing
            self.play_button.setIcon(
                symbol("play", theme.BLACK if playing else "#ffffff")
            )

    def refresh(self):
        """Allinea i comandi a ciò che fa il motore (chat, Auto DJ)."""
        engine, deck = self.engine, self.deck
        rate = float(engine.playback_rates[deck])

        if self.bpm:
            self.bpm_label.setText(f"{self.bpm * rate:.1f}")

        if not self.tempo.isSliderDown():
            self.tempo.blockSignals(True)
            self.tempo.setValue(int(round((rate - 1) * 1000)))
            self.tempo.blockSignals(False)

        self.tempo_label.setText(f"{(rate - 1) * 100:+.1f}%")
        self.echo_button.setChecked(engine.effects[deck]["echo"])
        self.filter_button.setChecked(engine.effects[deck]["filter"])
        loop = engine.get_loop_status(deck)

        for amount, button in self.loop_buttons.items():
            button.setChecked(loop["enabled"] and loop["bars"] == amount)


class ConsoleUI:
    """Da unire alla finestra principale."""

    # ==================================================
    # FINESTRA
    # ==================================================

    def build_interface(self):
        central = QWidget()
        self.setCentralWidget(central)
        self.setWindowIcon(app_icon())
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(7)
        root.addWidget(self._top_bar())

        self.waves = DualWave(self.engine)
        root.addWidget(self.waves, 2)
        root.addLayout(self._decks_row(), 0)
        root.addWidget(self._strip())
        self.waves.frame.connect(self.animate)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.addTab(self._library_page(), "LIBRERIA")
        self.add_page(self.build_setlist_page(), "SCALETTE")
        self.add_page(self.build_set_page(), "PROVE")
        self.add_page(self.build_history_page(), "STORICO")
        self.add_page(self.build_auto_dj_page(), "AUTO DJ")
        self.add_page(self._mashup_page(), "MASHUP")

        self.lower = QSplitter(Qt.Orientation.Horizontal)
        self.lower.setChildrenCollapsible(False)
        self.lower.setHandleWidth(7)
        self.lower.addWidget(self.tabs)
        self.lower.addWidget(self._chat_panel())
        self.lower.setStretchFactor(0, 3)
        self.lower.setStretchFactor(1, 1)
        self.lower.setSizes([1100, 400])
        root.addWidget(self.lower, 5)

        self.apply_style()
        self.chat_output.append(
            f"<b>AI DJ:</b> Benvenuto in {APP_NAME}! Dimmi che musica vuoi, "
            "oppure premi AUTO DJ."
        )

    def apply_style(self):
        self.setStyleSheet(theme.STYLE)

    def add_page(self, page, title):
        """
        Aggiunge una scheda. In una finestra piccola la pagina scorre,
        invece di schiacciare i pannelli uno sull'altro.
        """
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(page)
        self.tabs.addTab(area, title)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        roomy = self.height() >= COMPACT_HEIGHT

        for widget in (
            self.chips, self.ai_label, self.auto_stems_check,
            self.source_label
        ):
            widget.setVisible(roomy)

    def _top_bar(self):
        bar = QFrame()
        bar.setObjectName("topBar")
        bar.setFixedHeight(54)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(8, 3, 12, 3)
        layout.setSpacing(10)

        logo = QLabel()
        picture = QPixmap(str(ASSETS / "logo.png"))
        ratio = self.devicePixelRatioF()
        picture = picture.scaled(
            int(46 * ratio), int(46 * ratio),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )
        picture.setDevicePixelRatio(ratio)
        logo.setPixmap(picture)
        name = QLabel(
            f"F<span style='color:{theme.BRIGHT}'>G</span> "
            f"<span style='color:{theme.BRIGHT}'>DJ</span> STUDIO"
        )
        name.setObjectName("wordmark")

        self.status_label = ElidedLabel("● PRONTO")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Analisi e stem in corso: qui non spostano il resto.
        self.analysis_progress = QProgressBar()
        self.stem_progress = QProgressBar()
        progress = QVBoxLayout()
        progress.setSpacing(4)
        progress.addStretch()

        for progress_bar in (self.analysis_progress, self.stem_progress):
            progress_bar.setFixedWidth(PROGRESS_WIDTH)
            progress_bar.hide()
            progress.addWidget(progress_bar)

        progress.addStretch()

        self.master_volume = QSlider(Qt.Orientation.Horizontal)
        self.master_volume.setRange(0, 100)
        self.master_volume.setValue(85)
        self.master_volume.setFixedWidth(120)
        self.master_volume.setToolTip("Volume generale")
        self.master_volume.valueChanged.connect(
            lambda value: self.engine.set_master_volume(value / 100)
        )
        self.output_button = small_button(
            "USCITA AUDIO", "Dove mandare il suono: cuffie, casse, console…"
        )
        menu = QMenu(self.output_button)
        menu.aboutToShow.connect(self.fill_output_menu)
        self.output_button.setMenu(menu)
        self.master_meter = Meter()
        master = QVBoxLayout()
        master.setSpacing(3)
        master.addStretch()
        master.addWidget(self.master_meter)
        master.addWidget(self.master_volume)
        master.addStretch()

        self.clock_label = QLabel(time.strftime("%H:%M"))
        self.clock_label.setObjectName("clock")

        layout.addWidget(logo)
        layout.addWidget(name)
        layout.addWidget(self.status_label, 1)
        layout.addLayout(progress)
        layout.addWidget(self.output_button)
        layout.addWidget(caption("MASTER"))
        layout.addLayout(master)
        layout.addSpacing(6)
        layout.addWidget(self.clock_label)
        return bar

    # ==================================================
    # DECK E MIXER
    # ==================================================

    def _decks_row(self):
        row = QHBoxLayout()
        row.setSpacing(7)
        self.deck_a = DeckPanel(0, self.engine)
        self.deck_b = DeckPanel(1, self.engine)
        self.stem_panel_a = self.deck_a.stems
        self.stem_panel_b = self.deck_b.stems

        for deck, panel in enumerate((self.deck_a, self.deck_b)):
            panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            panel.play_button.clicked.connect(
                lambda checked=False, d=deck: self.on_play_button(d)
            )
            panel.pause_button.clicked.connect(
                lambda checked=False, d=deck: self.pause_deck(d)
            )
            panel.stop_button.clicked.connect(
                lambda checked=False, d=deck: self.stop_deck(d)
            )
            panel.seekRequested.connect(
                lambda position, d=deck: self.engine.seek(d, position)
            )
            panel.rateRequested.connect(
                lambda rate, d=deck: self.set_deck_rate(d, rate)
            )
            panel.tempo.sliderReleased.connect(self.replan_mix)
            panel.echo_button.clicked.connect(
                lambda checked=False, d=deck: self.toggle_effect(d, "echo")
            )
            panel.filter_button.clicked.connect(
                lambda checked=False, d=deck: self.toggle_effect(d, "filter")
            )
            panel.reset_button.clicked.connect(
                lambda checked=False, d=deck: self.reset_deck_sound(d)
            )
            for amount, button in panel.loop_buttons.items():
                button.clicked.connect(
                    lambda checked, d=deck, bars=amount:
                    self.set_manual_loop(bars, d) if checked
                    else self.disable_manual_loop(d)
                )
            panel.loop_off_button.clicked.connect(
                lambda checked=False, d=deck: self.disable_manual_loop(d)
            )

        row.addWidget(self.deck_a, 1)
        row.addWidget(self._mixer())
        row.addWidget(self.deck_b, 1)
        return row

    def _mixer(self):
        mixer = QFrame()
        mixer.setObjectName("mixerPanel")
        mixer.setFixedWidth(236)
        layout = QVBoxLayout(mixer)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        channels = QHBoxLayout()
        channels.setSpacing(7)
        self.knobs = [{}, {}]
        self.meters = []
        faders = []

        for deck in (0, 1):
            column = QVBoxLayout()
            column.setSpacing(2)

            for band, name in EQ:
                knob = Knob(name, deck)
                knob.valueChanged.connect(
                    lambda value, d=deck, b=band:
                    self.engine.set_eq(d, b, value / 100)
                )
                self.knobs[deck][band] = knob
                column.addWidget(knob)

            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(0, 100)
            slider.setValue(100)
            slider.setMinimumWidth(26)
            slider.setToolTip(f"Volume del deck {'AB'[deck]}")
            slider.valueChanged.connect(
                lambda value, d=deck: self.engine.set_volume(d, value / 100)
            )
            meter = Meter(deck)
            self.meters.append(meter)
            faders.append(slider)
            parts = (column, slider, meter)

            for part in (parts if deck == 0 else reversed(parts)):
                if part is column:
                    channels.addLayout(column)
                else:
                    channels.addWidget(part)
            if deck == 0:
                channels.addStretch()

        self.volume_a, self.volume_b = faders
        layout.addLayout(channels, 1)

        self.crossfader = QSlider(Qt.Orientation.Horizontal)
        self.crossfader.setObjectName("crossfader")
        self.crossfader.setRange(0, 100)
        self.crossfader.setValue(0)
        self.crossfader.setMinimumHeight(26)
        self.crossfader.setToolTip("Crossfader: da un deck all'altro")
        self.crossfader.valueChanged.connect(
            lambda value: self.engine.set_crossfader(value / 100)
        )
        across = QHBoxLayout()
        across.addWidget(caption("A"))
        across.addWidget(self.crossfader, 1)
        across.addWidget(caption("B"))
        layout.addLayout(across)
        return mixer

    def _strip(self):
        """Auto DJ e transizione: sempre in vista."""
        strip = QFrame()
        strip.setObjectName("strip")
        layout = QHBoxLayout(strip)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(8)

        self.auto_button = QPushButton("✦ AUTO DJ")
        self.auto_button.setObjectName("autoButton")
        self.auto_button.setCheckable(True)
        self.auto_button.setToolTip(
            "Sceglie e mixa da solo; premi ancora per fermarlo"
        )
        self.auto_button.clicked.connect(lambda: self.on_auto_button())
        self.mix_now_button = QPushButton("MIXA ORA")
        self.mix_now_button.setToolTip("Passa subito al prossimo brano")
        self.mix_now_button.clicked.connect(
            lambda: self.say(self.mix_next())
        )
        self.transition_label = ElidedLabel(
            "Nessuna transizione in programma"
        )
        layout.addWidget(self.auto_button)
        layout.addWidget(self.mix_now_button)
        layout.addWidget(self.transition_label, 1)
        layout.addLayout(self.build_vote_row())
        return strip

    # ==================================================
    # AZIONI DEI COMANDI
    # ==================================================

    def on_play_button(self, deck):
        if self.engine.playing[deck]:
            self.pause_deck(deck)
        else:
            self.play_deck(deck)

        self.update_console()

    def on_auto_button(self):
        if self.auto_dj or self.resume_auto:
            self.say(self.cmd_auto_dj(False))
        else:
            self.toggle_auto_dj()

        self.update_console()

    def set_deck_rate(self, deck, rate):
        # Durante un mix la velocità serve a tenere insieme i brani.
        if not self.engine.transition and self.deck_tracks[deck]:
            self.engine.set_rate(deck, rate)

    def toggle_effect(self, deck, effect):
        enabled = not self.engine.effects[deck][effect]
        self.engine.set_effect_amount(deck, effect, 0.55)
        self.engine.set_effect(deck, effect, enabled)

    def reset_deck_sound(self, deck):
        self.get_stem_panel(deck).reset_controls()
        self.engine.reset_eq(deck)

        for effect in ("echo", "filter"):
            self.engine.set_effect(deck, effect, False)

    def load_on_free_deck(self):
        """Doppio clic su un brano: va nel deck che non sta suonando."""
        busy = self.engine.playing
        if all(busy) or self.next_track:
            self.say(
                "I due deck sono occupati: scrivi «metti» e il titolo e lo "
                "mixo io."
            )
            return
        self.load_selected(1 if busy[0] else 0)

    def animate(self):
        """A ogni fotogramma: piatti e livelli, insieme alle onde."""
        engine = self.engine
        levels, engine.levels = engine.levels, [0.0, 0.0, 0.0]

        for deck, panel in enumerate((self.deck_a, self.deck_b)):
            panel.vinyl.set_position(
                self.waves.heads[deck], engine.get_duration(deck)
            )
            self.meters[deck].set_level(levels[deck])

        self.master_meter.set_level(levels[2])

    def update_console(self):
        """Dieci volte al secondo: manopole e pulsanti."""
        engine = self.engine

        for deck, panel in enumerate((self.deck_a, self.deck_b)):
            panel.refresh()
            for band, knob in self.knobs[deck].items():
                knob.set_value(int(round(engine.eq[deck][band] * 100)))

        self.auto_button.setChecked(self.auto_dj or self.resume_auto)
        now = time.strftime("%H:%M")

        if self.clock_label.text() != now:
            self.clock_label.setText(now)

    # ==================================================
    # SCHEDE IN BASSO
    # ==================================================

    def _library_page(self):
        page = QWidget()
        root = QHBoxLayout(page)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(8)

        self.track_list = TrackTable()
        self.track_list.customContextMenuRequested.connect(
            self.open_track_menu
        )
        self.track_list.itemDoubleClicked.connect(
            lambda *_: self.load_on_free_deck()
        )
        self.track_list.itemChanged.connect(self.on_track_checked)
        playlists = self.build_playlist_panel()
        playlists.setFixedWidth(206)
        root.addWidget(playlists)

        right = QVBoxLayout()
        right.setSpacing(6)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Cerca titolo o artista...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumWidth(90)
        self.search_input.textChanged.connect(self.search_library)
        self.count_label = QLabel()
        self.count_label.setObjectName("artistName")

        more = QPushButton("AGGIUNGI")
        more.setToolTip("Aggiunge musica alla libreria")
        menu = QMenu(more)
        for text, action in (
            ("Importa brani...", self.import_files),
            ("Importa cartella...", self.import_folder),
            (None, None),
            ("Separa gli stem del brano scelto", self.separate_selected_track),
            ("Analizza la libreria", self.analyze_library)
        ):
            if text:
                menu.addAction(text).triggered.connect(
                    lambda checked=False, run=action: run()
                )
            else:
                menu.addSeparator()
        menu.addSeparator()
        menu.addMenu(self.stem_menu)
        more.setMenu(menu)

        add_to = QPushButton("IN PLAYLIST")
        add_menu = QMenu(add_to)
        add_menu.aboutToShow.connect(lambda: self.fill_add_menu(add_menu))
        add_to.setMenu(add_menu)
        add_to.setToolTip("Aggiunge i brani scelti a una playlist")
        tools.addWidget(self.search_input, 1)
        self.tick_button = QPushButton("✓ TUTTI")
        self.tick_button.clicked.connect(lambda: self.tick_all())
        tools.addWidget(self.tick_button)
        tools.addWidget(self.count_label)
        tools.addWidget(more)
        tools.addWidget(add_to)

        delete = QPushButton("ELIMINA")
        delete.setToolTip(
            "Elimina dalla libreria i brani scelti (tasto Canc)"
        )
        delete.clicked.connect(lambda: self.ask_delete_tracks())
        tools.addWidget(delete)
        # Sui portatili Mac il tasto per cancellare è Backspace.
        key = QShortcut(
            QKeySequence(Qt.Key.Key_Backspace) if MAC
            else QKeySequence(QKeySequence.StandardKey.Delete),
            self.track_list
        )
        key.setContext(Qt.ShortcutContext.WidgetShortcut)
        key.activated.connect(self.ask_delete_tracks)

        for deck in (0, 1):
            button = QPushButton(f"→ {'AB'[deck]}")
            button.setToolTip(f"Carica il brano scelto nel deck {'AB'[deck]}")
            button.clicked.connect(
                lambda checked=False, d=deck: self.load_selected(d)
            )
            tools.addWidget(button)

        right.addLayout(tools)
        right.addWidget(self.track_list, 1)
        self.auto_stems_check = QCheckBox(
            "Separa da solo gli stem dei brani importati o caricati"
        )
        self.auto_stems_check.setChecked(
            self.settings.value("stem_automatici", True, type=bool)
        )
        self.auto_stems_check.toggled.connect(self.on_auto_stems_changed)
        right.addWidget(self.auto_stems_check)
        root.addLayout(right, 1)
        return page

    def _mashup_page(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)
        box = QGroupBox("MASHUP E REMIX")
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)

        for row, (text, action, hint, primary) in enumerate((
            ("REMIX CONTINUO", self.configure_auto_mashup,
             "L'Auto DJ intreccia un brano con l'altro senza mai fermarsi.",
             True),
            ("MASHUP ADESSO", self.configure_manual_mashup,
             "Mette la voce di un altro brano sulla base che sta suonando.",
             False),
            ("STEM IN A", lambda: self.load_selected_stems(0),
             "Carica nel deck A gli stem del brano scelto in libreria.",
             False),
            ("STEM IN B", lambda: self.load_selected_stems(1),
             "Carica nel deck B gli stem del brano scelto in libreria.",
             False)
        )):
            button = QPushButton(text)
            button.setObjectName("primaryButton" if primary else "")
            button.clicked.connect(lambda checked=False, run=action: run())
            label = QLabel(hint)
            label.setObjectName("artistName")
            label.setWordWrap(True)
            grid.addWidget(button, row, 0)
            grid.addWidget(label, row, 1)

        grid.setColumnStretch(1, 1)
        root.addWidget(box)
        note = QLabel(
            "Per scegliere tu i brani scrivi in chat, per esempio «mashup "
            "tra Alright e SexyBack» oppure «voce di Alright sulla base di "
            "SexyBack»."
        )
        note.setObjectName("artistName")
        note.setWordWrap(True)
        root.addWidget(note)
        root.addStretch()
        return page

    def _chat_panel(self):
        panel = QFrame()
        panel.setObjectName("sidePanel")
        panel.setMinimumWidth(270)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(9, 7, 9, 9)
        layout.setSpacing(6)
        title = QLabel("CHAT CON IL DJ")
        title.setObjectName("sectionTitle")
        title.setStyleSheet("background: transparent;")
        self.ai_label = ElidedLabel("Modello AI: ricerca in corso...")
        self.ai_label.setObjectName("artistName")
        self.ai_label.setStyleSheet("background: transparent;")

        self.chat_output = QTextEdit()
        self.chat_output.setReadOnly(True)
        self.chat_output.setMinimumHeight(60)
        self.chat_output.document().setDefaultStyleSheet(
            f"b {{ color: {theme.BRIGHT}; }}"
        )
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Scrivi al DJ...")
        self.chat_input.returnPressed.connect(lambda: self.send_chat())
        send = QPushButton("INVIA")
        send.setObjectName("primaryButton")
        send.clicked.connect(lambda: self.send_chat())

        self.chips = QWidget()
        self.chips.setStyleSheet("QWidget { background: transparent; }")
        chips = QGridLayout(self.chips)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(5)

        for index, (name, phrase) in enumerate((
            ("Musica", "Metti musica"), ("E dopo?", "Cosa metti dopo?"),
            ("Mashup", "Fai un mashup"), ("Più energia", "Più energia"),
            ("Scaletta", "Prepara una scaletta"), ("Aiuto", "Aiuto")
        )):
            button = small_button(name, f"Scrive «{phrase}»")
            button.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
            )
            button.clicked.connect(
                lambda checked=False, text=phrase: self.send_chat(text)
            )
            chips.addWidget(button, index // 3, index % 3)

        line = QHBoxLayout()
        line.setSpacing(6)
        line.addWidget(self.chat_input, 1)
        line.addWidget(send)
        layout.addWidget(title)
        layout.addWidget(self.ai_label)
        layout.addWidget(self.chat_output, 1)
        layout.addWidget(self.chips)
        layout.addLayout(line)
        return panel
