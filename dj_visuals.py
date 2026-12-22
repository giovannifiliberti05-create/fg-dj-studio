
import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import (
    QPainter,
    QColor,
    QPen,
    QBrush,
    QRadialGradient
)
from PySide6.QtWidgets import QWidget


class VinylDeck(QWidget):

    def __init__(self, title="DECK A", parent=None):
        super().__init__(parent)

        self.title = title
        self.rotation = 0.0
        self.playing = False

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.animate)
        self.timer.start(30)

        self.setMinimumSize(220, 220)

    def set_playing(self, playing):
        self.playing = bool(playing)

    def animate(self):

        if self.playing:
            self.rotation = (
                self.rotation + 2.5
            ) % 360

            self.update()

    def paintEvent(self, event):

        painter = QPainter(self)

        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        size = min(
            self.width(),
            self.height()
        )

        center_x = self.width() / 2
        center_y = self.height() / 2

        radius = size * 0.43

        painter.translate(
            center_x,
            center_y
        )

        painter.setPen(Qt.PenStyle.NoPen)

        gradient = QRadialGradient(
            0,
            0,
            radius
        )

        gradient.setColorAt(
            0.0,
            QColor("#333333")
        )

        gradient.setColorAt(
            0.75,
            QColor("#111111")
        )

        gradient.setColorAt(
            1.0,
            QColor("#050505")
        )

        painter.setBrush(QBrush(gradient))

        painter.drawEllipse(
            int(-radius),
            int(-radius),
            int(radius * 2),
            int(radius * 2)
        )

        painter.save()

        painter.rotate(self.rotation)

        for ring in range(1, 10):

            r = radius * (
                0.48 + ring * 0.045
            )

            painter.setBrush(Qt.BrushStyle.NoBrush)

            painter.setPen(
                QPen(
                    QColor("#444444"),
                    1
                )
            )

            painter.drawEllipse(
                int(-r),
                int(-r),
                int(r * 2),
                int(r * 2)
            )

        painter.restore()

        label_radius = radius * 0.30

        painter.setBrush(
            QColor("#00bcd4")
        )

        painter.drawEllipse(
            int(-label_radius),
            int(-label_radius),
            int(label_radius * 2),
            int(label_radius * 2)
        )

        painter.setBrush(
            QColor("#111111")
        )

        painter.drawEllipse(
            -5,
            -5,
            10,
            10
        )

        painter.resetTransform()

        painter.setPen(
            QColor("#ffffff")
        )

        painter.drawText(
            0,
            15,
            self.width(),
            25,
            Qt.AlignmentFlag.AlignCenter,
            self.title
        )

        painter.end()
