"""Apre la finestra vera, mixa i due suoni di prova e cerca testi tagliati."""

import sys
import time

sys.path.insert(0, ".")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import main

out = sys.argv[1]
app = QApplication([])
window = main.MainWindow()
window.show()
engine = window.engine
print("audio:", engine.stream_error or "uscita audio aperta")


def wait(seconds):
    end = time.time() + seconds
    while time.time() < end or window.load_workers:
        app.processEvents()
        time.sleep(0.01)


def cut():
    found = []
    for part in window.findChildren(QPushButton) + window.findChildren(QLabel):
        if not part.isVisible() or not part.text():
            continue
        needed = part.minimumSizeHint()
        if part.height() < needed.height():
            found.append(("basso", part.text()[:30]))
        if isinstance(part, QPushButton) and (
            part.fontMetrics().horizontalAdvance(part.text())
            > part.width() - 6
        ):
            found.append(("stretto", part.text()[:30]))
    return found


wait(2)
tracks = window.library.get_all_tracks()
print("brani:", [t["title"] for t in tracks])
window.load_track(0, tracks[0])
wait(2)
window.start_auto_dj()
wait(3)
print("prossimo:", window.next_track and window.next_track["title"],
      "|", window.transition_label.text())
assert window.next_track, "l'Auto DJ non ha scelto il brano"

for width, height in ((1545, 950), (1280, 720)):
    window.resize(width, height)
    wait(0.5)
    for index in range(window.tabs.count()):
        window.tabs.setCurrentIndex(index)
        wait(0.3)
        window.grab().save(f"{out}/{width}_{index}.png")
        print(width, index, (window.width(), window.height()), cut())

window.close()
print("FINESTRA RIUSCITA")
