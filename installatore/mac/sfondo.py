"""Disegna lo sfondo della finestra del .dmg: python3 sfondo.py cartella."""

import os
import sys

from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter,
    QPainterPath, QPen
)

WIDTH, HEIGHT = 660, 500
# Centro delle icone: gli stessi numeri sono in finestra.py.
LEFT, RIGHT, TOP, BOTTOM = 175, 485, 166, 358


def text(painter, y, size, words, color, bold=False):
    font = QFont(".AppleSystemUIFont")
    font.setPixelSize(size)
    font.setBold(bold)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(
        QRectF(0, y, WIDTH, size * 1.5), Qt.AlignmentFlag.AlignCenter, words
    )


def draw(scale):
    image = QImage(
        WIDTH * scale, HEIGHT * scale, QImage.Format.Format_RGB32
    )
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    shade = QLinearGradient(0, 0, 0, HEIGHT)
    shade.setColorAt(0, QColor("#1f1033"))
    shade.setColorAt(1, QColor("#07050c"))
    painter.fillRect(0, 0, WIDTH, HEIGHT, shade)

    text(painter, 26, 21, "Trascina FG DJ STUDIO in Applicazioni", "#f4f0fa",
         True)

    # Freccia dall'app alla cartella.
    painter.setPen(QPen(
        QColor("#b95cff"), 7, Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
    ))
    painter.drawLine(QPointF(280, TOP), QPointF(378, TOP))
    head = QPainterPath(QPointF(358, TOP - 20))
    head.lineTo(380, TOP)
    head.lineTo(358, TOP + 20)
    painter.drawPath(head)

    painter.setPen(QPen(QColor("#2e2540"), 1))
    painter.drawLine(QPointF(40, 270), QPointF(WIDTH - 40, 270))
    text(painter, 278, 12, "FACOLTATIVI", "#988fac", True)

    # Il Finder scrive i nomi in nero o in bianco secondo il tema del Mac:
    # su questo viola si leggono entrambi.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#8a6cb4"))

    for x, y, wide in (
        (LEFT, TOP, 150), (RIGHT, TOP, 150),
        (LEFT, BOTTOM, 190), (RIGHT, BOTTOM, 150)
    ):
        painter.drawRoundedRect(
            QRectF(x - wide / 2, y + 48, wide, 24), 12, 12
        )

    text(painter, 456, 12, "Al primo avvio il Mac lo blocca: Impostazioni di "
         "Sistema → Privacy e sicurezza → Apri comunque", "#cfc4e2")
    painter.end()
    return image


app = QGuiApplication([])

for scale, name in ((1, "sfondo.png"), (2, "sfondo@2x.png")):
    draw(scale).save(str(Path(sys.argv[1]) / name))
