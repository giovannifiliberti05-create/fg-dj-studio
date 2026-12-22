"""
Elenchi di brani della pagina Scalette: ogni riga ha titolo, artista, una
nota colorata e un pulsante. I brani si trascinano da un elenco all'altro.
"""

import json

from PySide6.QtCore import QEvent, QMimeData, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QListWidget, QListWidgetItem, QStyle,
    QStyledItemDelegate
)

import theme


ROLE = Qt.ItemDataRole.UserRole
ARTIST, NOTE, COLOR, BUTTON, FAINT = (ROLE + n for n in range(1, 6))
SONGS_MIME = "application/x-fgdj-brani"
BUTTON_WIDTH = 34
NOTE_WIDTH = 92


class SongDelegate(QStyledItemDelegate):

    def sizeHint(self, option, index):
        return QSize(120, 30)

    @staticmethod
    def button_rect(rect):
        return QRect(
            rect.right() - BUTTON_WIDTH + 1, rect.top() + 3,
            BUTTON_WIDTH - 5, rect.height() - 6
        )

    def paint(self, painter, option, index):
        rect = option.rect
        state = option.state
        painter.save()

        if state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(theme.DEEP))
        elif state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(rect, QColor("#1a1427"))

        sign = index.data(BUTTON)
        box = self.button_rect(rect)
        view = self.parent()
        hot = view.hot_row == index.row()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.BRIGHT if hot else theme.LINE)))
        painter.setBrush(QColor(theme.PURPLE if hot else theme.RAISED))
        painter.drawRoundedRect(box, 4, 4)
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(
            theme.WHITE if hot else theme.GREEN if sign == "✓"
            else theme.MUTED if sign == "✕" else theme.BRIGHT
        ))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, sign)

        side = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.setFont(option.font)
        right = box.left() - 8
        note = index.data(NOTE)

        if rect.width() > 260:
            painter.setPen(QColor(index.data(COLOR) or theme.MUTED))
            painter.drawText(
                QRect(right - NOTE_WIDTH, rect.top(), NOTE_WIDTH,
                      rect.height()), side, note or ""
            )
            right -= NOTE_WIDTH + 6

        left = rect.left() + 8
        metrics = option.fontMetrics
        title = metrics.elidedText(
            index.data(), Qt.TextElideMode.ElideRight, right - left
        )
        painter.setPen(QColor(index.data(FAINT) or theme.WHITE))
        painter.drawText(
            QRect(left, rect.top(), right - left, rect.height()), side, title
        )
        left += metrics.horizontalAdvance(title) + 10

        if right - left > 40:
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(
                QRect(left, rect.top(), right - left, rect.height()), side,
                metrics.elidedText(
                    index.data(ARTIST) or "", Qt.TextElideMode.ElideRight,
                    right - left
                )
            )

        painter.restore()


class SongRows(QListWidget):
    """
    pressed_song: pulsante della riga (id). chosen: doppio clic o Invio (elenco
    di id). removed: tasto Canc. dropped: brani lasciati qui (id, posto).
    """

    pressed_song = Signal(str)
    chosen = Signal(list)
    removed = Signal(list)
    dropped = Signal(list, int)

    def __init__(self, empty_text="", parent=None):
        super().__init__(parent)
        self.empty_text = empty_text
        self.hot_row = -1
        self.setItemDelegate(SongDelegate(self))
        self.setMouseTracking(True)
        self.setMinimumHeight(120)
        self.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)

    def add_song(self, track, title, button, note="", color=None, faint=None):
        item = QListWidgetItem(title)
        item.setData(ROLE, track["id"])
        item.setToolTip(f"{track['title']} - {track['artist']}")
        self.addItem(item)
        self.dress(item, button, note, color, faint)
        item.setData(ARTIST, track["artist"])
        return item

    @staticmethod
    def dress(item, button, note="", color=None, faint=None):
        item.setData(BUTTON, button)
        item.setData(NOTE, note)
        item.setData(COLOR, color)
        item.setData(FAINT, faint)

    def selected_ids(self):
        rows = sorted(self.row(item) for item in self.selectedItems())
        return [self.item(row).data(ROLE) for row in rows]

    # ---- pulsante della riga ----

    def _button_row(self, point):
        item = self.itemAt(point)

        if item and SongDelegate.button_rect(
            self.visualItemRect(item)
        ).adjusted(-3, -3, 5, 3).contains(point):
            return self.row(item)
        return -1

    def _heat(self, row):
        if row != self.hot_row:
            self.hot_row = row
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if row >= 0
                else Qt.CursorShape.ArrowCursor
            )
            self.viewport().update()

    def mousePressEvent(self, event):
        row = self._button_row(event.position().toPoint())

        if event.button() == Qt.MouseButton.LeftButton and row >= 0:
            self.pressed_song.emit(self.item(row).data(ROLE))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not event.buttons():
            self._heat(self._button_row(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self._heat(-1)
        return super().viewportEvent(event)

    def mouseDoubleClickEvent(self, event):
        point = event.position().toPoint()

        if self._button_row(point) >= 0:
            # Due clic veloci sul pulsante valgono come due clic.
            self.mousePressEvent(event)
        elif self.itemAt(point):
            self.chosen.emit([self.itemAt(point).data(ROLE)])

    def keyPressEvent(self, event):
        ids = self.selected_ids()

        if ids and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.chosen.emit(ids)
        elif ids and event.key() in (
            Qt.Key.Key_Delete, Qt.Key.Key_Backspace
        ):
            self.removed.emit(ids)
        else:
            super().keyPressEvent(event)

    # ---- trascinamento ----

    def mimeTypes(self):
        return [SONGS_MIME]

    def mimeData(self, items):
        data = QMimeData()
        rows = sorted(self.row(item) for item in items)
        data.setData(SONGS_MIME, json.dumps(
            [self.item(row).data(ROLE) for row in rows]
        ).encode())
        return data

    def supportedDropActions(self):
        return Qt.DropAction.CopyAction

    def drop_row(self, point):
        item = self.itemAt(point)

        if not item:
            return self.count()
        return self.row(item) + (
            point.y() > self.visualItemRect(item).center().y()
        )

    def dropEvent(self, event):
        ids = json.loads(bytes(event.mimeData().data(SONGS_MIME)).decode())
        row = self.drop_row(event.position().toPoint())
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        self.dropped.emit(ids, row)

    def paintEvent(self, event):
        super().paintEvent(event)

        if not self.count() and self.empty_text:
            painter = QPainter(self.viewport())
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(
                self.viewport().rect().adjusted(16, 8, -16, -8),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self.empty_text
            )
            painter.end()
