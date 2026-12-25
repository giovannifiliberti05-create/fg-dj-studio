"""Componenti grafici della console: onde, piatti, manopole, livelli."""

import math
import time

import numpy as np

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPen,
    QPixmap, QPolygonF, QRadialGradient
)
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QSizePolicy, QTreeWidget,
    QTreeWidgetItem, QWidget
)

import theme

from audio_engine import DETAIL_RATE
from beat_tracker import BeatMap


class ElidedLabel(QLabel):
    """Etichetta su una riga: se lo spazio non basta accorcia con «…»."""

    def __init__(self, text="", padding=0, max_width=0):
        super().__init__()
        self.full_text = ""
        self.padding = padding
        self.max_width = max_width
        self.setMinimumWidth(40)
        self.setSizePolicy(
            QSizePolicy.Policy.Maximum if max_width
            else QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Fixed
        )
        self.setText(text)

    def text(self):
        return self.full_text

    def setText(self, text):
        text = str(text)

        if text != self.full_text:
            self.full_text = text
            self.setToolTip(text)
            self.updateGeometry()

        self._elide()

    def _elide(self):
        shown = self.fontMetrics().elidedText(
            self.full_text, Qt.TextElideMode.ElideRight,
            max(0, self.width() - self.padding)
        )

        if shown != super().text():
            super().setText(shown)

    def sizeHint(self):
        self.ensurePolished()
        width = (
            self.fontMetrics().horizontalAdvance(self.full_text)
            + self.padding + 4
        )

        if self.max_width:
            width = min(width, self.max_width)

        return QSize(width, super().sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


def symbol(kind, color="#ffffff"):
    """Simboli dei pulsanti: disegnati, perché i caratteri ▶ e ■ in Windows
    possono diventare emoji colorate."""
    picture = QPixmap(28, 28)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))

    if kind == "play":
        painter.drawPolygon(QPolygonF([
            QPointF(7, 4), QPointF(24, 14), QPointF(7, 24)
        ]))
    elif kind == "pause":
        painter.drawRect(QRectF(6, 5, 6, 18))
        painter.drawRect(QRectF(16, 5, 6, 18))
    else:
        painter.drawRect(QRectF(6, 6, 16, 16))

    painter.end()
    return QIcon(picture)


def _rgb(color):
    return (color.red() << 16) | (color.green() << 8) | color.blue()


class DualWave(QWidget):
    """
    Le onde dei due brani che scorrono, una sopra l'altra, con i beat: se
    le righe combaciano i brani sono a tempo.
    """

    SPAN = 9.0    # secondi visibili
    # A ogni fotogramma: chi si muove con la musica si aggiorna insieme.
    frame = Signal()

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.details = [None, None]
        self._maps = [(None, None), (None, None)]
        # Posizione e istante dell'ultimo cambiamento, per muoversi fluide.
        self._seen = [(0.0, 0.0), (0.0, 0.0)]
        # Posizioni da disegnare e istante in cui sono state calcolate.
        self.heads = [0.0, 0.0]
        self._clock = time.perf_counter()
        self._tables = [None, None]
        self._drawn = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumHeight(60)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

    def sizeHint(self):
        return QSize(900, 118)

    def set_detail(self, deck, detail):
        self.details[deck] = detail
        self._drawn = None

    def tick(self):
        now = time.perf_counter()
        passed, self._clock = now - self._clock, now

        for deck in (0, 1):
            self.heads[deck] = self._follow(deck, now, passed)

        if not self.isVisible() or self.window().isMinimized():
            return

        self.frame.emit()
        state = (
            tuple(self.heads), tuple(self.engine.playing),
            self.width(), self.height()
        )

        if state != self._drawn:
            self._drawn = state
            self.update()

    def _follow(self, deck, now, passed):
        """
        Posizione da disegnare. L'audio avanza a blocchi, anche di un decimo
        di secondo: qui si scorre in modo continuo e si corregge piano la
        differenza. I salti veri (loop, spostamenti) si seguono subito.
        """
        value = float(self.engine.positions[deck])

        if value != self._seen[deck][0]:
            self._seen[deck] = (value, now)

        if not self.engine.playing[deck] or self.engine.monitor:
            return value

        rate = self.engine.playback_rates[deck]
        target = value + min(0.15, now - self._seen[deck][1]) * rate
        head = self.heads[deck] + passed * rate
        error = target - head
        return target if abs(error) > 0.12 else head + 0.1 * error

    def _beats(self, deck, first, last):
        grid = self.engine.grids[deck]

        if not grid:
            return ()

        if self._maps[deck][0] is not grid:
            self._maps[deck] = (grid, BeatMap(
                grid["bpm"], grid["first_downbeat"], grid.get("beats")
            ))

        beats = self._maps[deck][1]
        start = max(0, math.ceil(beats.beat(first)))
        stop = min(start + 80, math.floor(beats.beat(last)) + 1)
        return [(n, beats.time(n)) for n in range(start, stop)]

    def _table(self, deck, height, scale):
        """
        Colonne già colorate per ogni coppia di altezze (brano, batteria):
        a ogni fotogramma basta copiarle.
        """
        if self._tables[deck] is None or self._tables[deck][0] != (
            height, scale
        ):
            distance = np.abs(np.arange(height) - (height - 1) / 2)
            size = height // 2 + 1
            table = np.full((size, size, height), 0xFF0A0711, np.uint32)
            color = _rgb(theme.DECK_COLORS[deck].darker(165))
            bright = _rgb(theme.DECK_BRIGHT[deck])

            for level in range(1, size):
                table[level, :, distance < level] = 0xFF000000 | color
            for level in range(1, size):
                table[:, level, distance < level] = 0xFF000000 | bright

            self._tables[deck] = ((height, scale), table)

        return self._tables[deck][1]

    def _lane(self, deck, width, height, scale):
        """Una riga dell'immagine per ogni colonna dello schermo."""
        detail = self.details[deck]
        rate = float(self.engine.playback_rates[deck]) or 1.0
        step = self.SPAN / width * rate
        # Le colonne cadono sempre negli stessi punti del brano: scorrendo,
        # l'onda si sposta senza tremolare.
        first = int(round(self.heads[deck] / step)) - width // 2
        table = self._table(deck, height, scale)
        levels = np.zeros((2, width), dtype=np.intp)

        if detail is not None:
            index = (
                (first + np.arange(width)) * (step * DETAIL_RATE)
            ).astype(np.intp)
            start, stop = np.searchsorted(index, (0, detail.shape[1]))

            if first < 0:
                # Verso zero l'arrotondamento prende anche i tempi negativi.
                start = max(start, min(width, -first))

            if stop > start:
                half = (height - 14 * scale) / 2 / 255.0
                part = detail[:, index[start:stop]] * half
                # I colpi di batteria spiccano al centro.
                part[1] *= 0.8
                levels[:, start:stop] = np.clip(
                    np.rint(part), 0, table.shape[0] - 1
                )

        lane = table[levels[0], levels[1]]
        thin = max(1, int(scale))

        for number, moment in self._beats(
            deck, first * step, (first + width) * step
        ):
            column = int(round(moment / step)) - first

            if not 0 <= column < width:
                continue

            beat = number % 4
            tall = levels[:, column].max()
            edge = max(0, height // 2 - int(tall))
            line = lane[column:column + thin]
            shade = 0xFF241C36 if beat else 0xFF5B4A7D
            line[:, :edge] = line[:, height - edge:] = shade
            # Tacche ai bordi, sempre visibili: più alte sul primo beat.
            size = int((3 if beat else 7) * scale)
            tone = 0xFF8A7AAE if beat else 0xFFFFFFFF
            line = lane[column:column + (thin if beat else 2 * thin)]
            line[:, :size] = line[:, height - size:] = tone

        return lane

    def paintEvent(self, event):
        width, height = self.width(), self.height()
        # Sugli schermi ad alta densità si disegna ogni punto vero.
        scale = self.devicePixelRatioF()
        wide, tall = round(width * scale), round(height * scale)
        half = (tall - round(2 * scale)) // 2
        # Pixel opachi (0xFF): altrimenti sul Mac traspare lo sfondo della
        # finestra, bianco con il tema chiaro.
        image = np.full((tall, wide), 0xFF000000, dtype=np.uint32)
        image[:half] = self._lane(0, wide, half, scale).T
        image[tall - half:] = self._lane(1, wide, half, scale).T
        picture = QImage(
            image.data, wide, tall, wide * 4, QImage.Format.Format_RGB32
        )
        picture.setDevicePixelRatio(scale)
        painter = QPainter(self)
        painter.drawImage(0, 0, picture)
        center = width / 2
        glow = QLinearGradient(center - 14, 0, center + 14, 0)
        glow.setColorAt(0.0, QColor(157, 31, 255, 0))
        glow.setColorAt(0.5, QColor(157, 31, 255, 150))
        glow.setColorAt(1.0, QColor(157, 31, 255, 0))
        painter.fillRect(QRectF(center - 14, 0, 28, height), QBrush(glow))
        painter.fillRect(QRectF(center - 1, 0, 2, height), QColor("white"))
        painter.end()


class WaveformWidget(QWidget):
    """Tutto il brano in miniatura: un clic sposta la riproduzione."""

    seekRequested = Signal(float)

    def __init__(self, deck, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setMinimumWidth(120)
        self.samples = []
        self.position = 0.0
        self.duration = 0.0
        self.deck = deck
        self._pictures = None
        self._shown = None
        self.setToolTip("Clicca per spostare la riproduzione")

    def set_envelope(self, envelope, duration):
        self.samples = list(envelope)
        self.duration = float(duration)
        self._pictures = None
        self.update()

    def set_position(self, position, duration=None):
        self.position = max(0.0, float(position or 0.0))

        if duration is not None:
            self.duration = max(0.0, float(duration or 0.0))

        # Ridisegna solo se si vedrebbe la differenza.
        if self._played() != self._shown:
            self.update()

    def _played(self):
        return int(
            self.width() * min(1.0, self.position / self.duration)
        ) if self.duration > 0 else 0

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._pictures = None

    def mousePressEvent(self, event):
        if self.duration > 0:
            ratio = event.position().x() / max(1, self.width())
            self.seekRequested.emit(
                max(0.0, min(1.0, ratio)) * self.duration
            )

    def _draw(self, color):
        picture = QPixmap(self.size())
        picture.fill(QColor("#0a0711"))
        painter = QPainter(picture)
        width, middle = self.width(), self.height() / 2
        levels = np.interp(
            np.linspace(0, len(self.samples) - 1, width),
            np.arange(len(self.samples)), self.samples
        )
        painter.setPen(QPen(color, 1))

        for x, level in enumerate(levels):
            size = max(0.6, level * (middle - 2))
            painter.drawLine(
                QPointF(x, middle - size), QPointF(x, middle + size)
            )

        painter.end()
        return picture

    def paintEvent(self, event):
        painter = QPainter(self)
        played = self._shown = self._played()

        if not self.samples:
            painter.fillRect(self.rect(), QColor("#0a0711"))
            painter.end()
            return

        if self._pictures is None:
            color = theme.DECK_COLORS[self.deck]
            self._pictures = (self._draw(color), self._draw(QColor("#443a58")))

        height = self.height()
        painter.drawPixmap(0, 0, self._pictures[0], 0, 0, played, height)
        painter.drawPixmap(
            played, 0, self._pictures[1], played, 0,
            self.width() - played, height
        )
        painter.fillRect(played - 1, 0, 2, height, QColor("white"))
        painter.end()


class JogWheel(QWidget):
    """Il piatto: gira col brano, l'anello mostra quanto è passato."""

    def __init__(self, deck, parent=None):
        super().__init__(parent)
        self.deck = deck
        self.position = 0.0
        self.duration = 0.0
        self.playing = False
        self._base = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(118, 118)
        self.setMaximumSize(190, 190)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

    def sizeHint(self):
        return QSize(150, 150)

    def set_playing(self, playing):
        if playing != self.playing:
            self.playing = bool(playing)
            self._base = None
            self.update()

    def set_position(self, position, duration):
        if (position, duration) != (self.position, self.duration):
            self.position, self.duration = position, duration
            self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._base = None

    def _radius(self):
        return min(self.width(), self.height()) / 2 - 4

    def _draw_base(self):
        """Tutto quello che non cambia mentre gira."""
        scale = self.devicePixelRatioF()
        self._base = QPixmap(self.size() * scale)
        self._base.setDevicePixelRatio(scale)
        self._base.fill(QColor(theme.PANEL))
        painter = QPainter(self._base)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = self._radius() - 6
        shade = QRadialGradient(center, radius)
        shade.setColorAt(0.0, QColor("#2b2140"))
        shade.setColorAt(0.8, QColor("#0d0915"))
        shade.setColorAt(1.0, QColor("#050309"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(shade))
        painter.drawEllipse(center, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for ring in range(11):
            size = radius * (0.44 + ring * 0.05)
            painter.setPen(QPen(QColor(150, 120, 190, 38), 1))
            painter.drawEllipse(center, size, size)

        # Riflesso della luce, come sul vinile del logo.
        middle = radius * 0.7
        area = QRectF(
            center.x() - middle, center.y() - middle, 2 * middle, 2 * middle
        )
        pen = QPen(QColor(185, 150, 230, 26), radius * 0.5)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawArc(area, 110 * 16, 34 * 16)
        painter.drawArc(area, 290 * 16, 34 * 16)

        # Anello di sfondo ed etichetta al centro.
        radius = self._radius()
        color = theme.DECK_COLORS[self.deck]
        painter.setPen(QPen(QColor("#2e2540"), 4))
        painter.drawEllipse(center, radius, radius)
        label = radius * 0.36
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color if self.playing else color.darker(230))
        painter.drawEllipse(center, label, label)
        painter.setPen(QColor(
            "#07050c" if self.deck and self.playing else "white"
        ))
        font = QFont(theme.FONT)
        font.setPixelSize(max(12, int(radius * 0.36)))
        font.setWeight(QFont.Weight.Black)
        font.setItalic(True)
        painter.setFont(font)
        painter.drawText(
            QRectF(center.x() - label, center.y() - label,
                   2 * label, 2 * label),
            Qt.AlignmentFlag.AlignCenter, "FG"
        )
        painter.end()

    def paintEvent(self, event):
        if self._base is None or (
            self._base.devicePixelRatio() != self.devicePixelRatioF()
        ):
            self._draw_base()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(0, 0, self._base)
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = self._radius()
        color = theme.DECK_COLORS[self.deck]

        ring = QRectF(
            center.x() - radius, center.y() - radius, 2 * radius, 2 * radius
        )
        if self.duration > 0:
            painter.setPen(QPen(color, 4))
            share = min(1.0, self.position / self.duration)
            painter.drawArc(ring, 90 * 16, int(-share * 360 * 16))

        # 33 giri e un terzo al minuto.
        painter.save()
        painter.translate(center)
        painter.rotate(self.position * 200.0 % 360.0)
        painter.setPen(QPen(theme.DECK_BRIGHT[self.deck], 3))
        painter.drawLine(QPointF(0, -radius * 0.42), QPointF(0, -radius * 0.84))
        painter.restore()
        painter.end()


class Knob(QWidget):
    """Manopola: si trascina in alto o in basso, clic destro azzera."""

    valueChanged = Signal(int)

    def __init__(self, name, deck, parent=None):
        super().__init__(parent)
        self.name = name
        self.deck = deck
        self.value = 100
        self._grab = None
        self.setMinimumSize(46, 50)
        self.setMaximumHeight(64)
        self.setToolTip(f"{name}: trascina su o giù, clic destro per rimetterla al centro")

    def sizeHint(self):
        return QSize(46, 54)

    def set_value(self, value):
        """Aggiorna senza avvisare (valore cambiato dalla chat)."""
        if self._grab is None and value != self.value:
            self.value = value
            self.update()

    def _change(self, value):
        value = max(0, min(200, int(value)))

        if value != self.value:
            self.value = value
            self.update()
            self.valueChanged.emit(value)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self._grab = None
            self._change(100)
        elif event.button() == Qt.MouseButton.LeftButton:
            self._grab = (event.position().y(), self.value)

    def mouseMoveEvent(self, event):
        if self._grab:
            self._change(
                self._grab[1] + (self._grab[0] - event.position().y()) * 1.6
            )

    def mouseReleaseEvent(self, event):
        self._grab = None

    def mouseDoubleClickEvent(self, event):
        self._grab = None
        self._change(100)

    def wheelEvent(self, event):
        self._change(self.value + (10 if event.angleDelta().y() > 0 else -10))
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width(), self.height() - 13) - 6
        area = QRectF((self.width() - size) / 2, 3, size, size)
        painter.setPen(QPen(QColor("#33294a"), 3))
        painter.drawArc(area, 225 * 16, -270 * 16)
        turn = (self.value - 100) / 100 * 135
        painter.setPen(QPen(theme.DECK_COLORS[self.deck], 3))
        painter.drawArc(area, 90 * 16, int(-turn * 16))
        body = area.adjusted(5, 5, -5, -5)
        painter.setPen(QPen(QColor("#4a3d66"), 1))
        painter.setBrush(QColor("#1c1628"))
        painter.drawEllipse(body)
        painter.save()
        painter.translate(area.center())
        painter.rotate(turn)
        painter.setPen(QPen(QColor("white"), 2))
        painter.drawLine(
            QPointF(0, -body.height() * 0.18), QPointF(0, -body.height() * 0.46)
        )
        painter.restore()
        painter.setPen(QColor(theme.MUTED))
        font = QFont(theme.FONT)
        font.setPixelSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QRectF(0, self.height() - 13, self.width(), 13),
            Qt.AlignmentFlag.AlignCenter, self.name
        )
        painter.end()


class Meter(QWidget):
    """Livello del suono a tacche."""

    def __init__(self, deck=None, parent=None):
        super().__init__(parent)
        # Senza deck è quello generale, orizzontale.
        self.deck = deck
        self.level = 0.0
        self._clock = time.perf_counter()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

        if deck is None:
            self.setFixedSize(120, 10)
        else:
            self.setFixedWidth(8)
            self.setMinimumHeight(60)

    def set_level(self, peak):
        # In decibel da -40 a 0; scende piano, come le lancette vere.
        value = max(0.0, 1 + 20 * math.log10(max(peak, 1e-4)) / 40)
        now = time.perf_counter()
        value = max(value, self.level - 1.2 * (now - self._clock))
        self._clock = now

        if abs(value - self.level) > 0.004:
            self.level = value
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.PANEL))
        across = self.deck is None
        length = self.width() if across else self.height()
        count = length // 4

        for index in range(count):
            share = (index + 1) / count
            if share > self.level:
                color = QColor("#221a33")
            elif share > 0.93:
                color = QColor("#ff4d6a")
            elif across or not self.deck:
                color = QColor(theme.PURPLE)
            else:
                color = QColor("#dcd4ea")

            if across:
                painter.fillRect(index * 4, 0, 3, self.height(), color)
            else:
                painter.fillRect(
                    0, length - (index + 1) * 4, self.width(), 3, color
                )
        painter.end()


SORT_ROLE = Qt.ItemDataRole.UserRole + 1


class TrackItem(QTreeWidgetItem):

    def __lt__(self, other):
        column = self.treeWidget().sortColumn()
        mine = self.data(column, SORT_ROLE)
        yours = other.data(column, SORT_ROLE)

        if mine is None or yours is None:
            return self.text(column).lower() < other.text(column).lower()
        return mine < yours


class TrackTable(QTreeWidget):
    """Elenco dei brani a colonne; un clic sull'intestazione ordina."""

    COLUMNS = (
        "TITOLO", "ARTISTA", "BPM", "TON.", "DURATA", "ENERGIA",
        "DOPO QUESTO", "STATO", "GENERE"
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderLabels(self.COLUMNS)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setAllColumnsShowFocus(True)
        self.setSortingEnabled(True)
        header = self.header()
        # All'inizio nell'ordine della libreria o della playlist.
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorClearable(True)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(38)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

        for column, width in enumerate(
            (0, 150, 52, 44, 58, 62, 104, 88, 62)
        ):
            if column:
                header.setSectionResizeMode(
                    column, QHeaderView.ResizeMode.Interactive
                )
                header.resizeSection(column, width)

        # Accanto all'artista.
        header.moveSection(8, 2)
        header.setToolTip(
            "La spunta dice quali brani può scegliere l'Auto DJ. «Dopo "
            "questo»: come si lega a quello che suona, il suo posto in scaletta, o se è "
            "già stato suonato"
        )
        # Più brani insieme (Ctrl o Maiusc), da trascinare in una playlist.
        self.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def mouseDoubleClickEvent(self, event):
        """Due clic veloci sulla spunta non devono caricare il brano."""
        spot = event.position().toPoint()

        if self.columnAt(spot.x()) == 0 and spot.x() < 30:
            self.mousePressEvent(event)
        else:
            super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # In poco spazio restano le colonne più utili.
        width = self.viewport().width()
        for column, least in ((1, 520), (5, 700), (4, 640), (8, 580)):
            self.setColumnHidden(column, width < least)

    def count(self):
        return self.topLevelItemCount()

    def item(self, row):
        return self.topLevelItem(row)

    @staticmethod
    def track_id(item):
        return item.data(0, Qt.ItemDataRole.UserRole)
