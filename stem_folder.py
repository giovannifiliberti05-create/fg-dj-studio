"""
Dove salvare gli stem: scelta della cartella e spostamento di quelli già
fatti. Per certi brani gli stem sono l'unica copia rimasta, quindi il vecchio
file si cancella solo quando quello nuovo è completo e segnato in libreria.
"""

import errno
import hashlib
import json
import os
import shutil
import tempfile
import time

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

from music_library import STEM_FOLDER
from percorsi import DATA_DIR
from stem_separator import MIN_FREE_BYTES


BLOCK = 4 * 1024 ** 2
# Ogni quanto segnare in libreria i brani spostati (secondi).
SAVE_EVERY = 3.0


class MoveCancelled(Exception):
    """L'app si sta chiudendo."""


class MoveWorker(QThread):
    """Copia gli stem nella cartella nuova; i vecchi li toglie la finestra."""

    progress = Signal(int)
    moved = Signal(object)            # {file vecchio: file nuovo}
    finished_move = Signal(int, str)  # brani spostati, errore

    def __init__(self, moves):
        super().__init__()
        self.moves = moves
        self.stop = False
        self._done = self._total = 0

    def run(self):
        ready, count, error, last = {}, 0, "", time.monotonic()

        try:
            self._total = sum(
                old.stat().st_size for pairs in self.moves for old in pairs
                if old.is_file()
            )

            for pairs in self.moves:
                if not all(old.is_file() for old in pairs):
                    # Eliminato nel frattempo.
                    continue

                self._copy_track(pairs)
                ready.update(pairs)
                count += 1

                if time.monotonic() - last > SAVE_EVERY:
                    self.moved.emit(ready)
                    ready, last = {}, time.monotonic()
        except MoveCancelled:
            pass
        except Exception as problem:
            error = str(problem) or "errore sconosciuto"
            if getattr(problem, "errno", None) == errno.ENOSPC:
                error = "il disco è pieno"

        if ready:
            self.moved.emit(ready)
        self.finished_move.emit(count, error)

    def _copy_track(self, pairs):
        created = []

        try:
            for old, new in pairs.items():
                if new.exists() and os.path.samefile(old, new):
                    continue
                existed = new.exists()
                self._copy(old, new)
                if not existed:
                    created.append(new)
        except BaseException:
            # Un brano a metà non serve: l'originale è ancora al suo posto.
            for path in created:
                path.unlink()
            raise

    def _copy(self, old, new):
        new.parent.mkdir(parents=True, exist_ok=True)
        part = new.with_name(new.name + ".parte")
        size = old.stat().st_size

        try:
            if part.exists():
                part.unlink()
            try:
                # Stesso disco: un secondo nome per lo stesso file.
                os.link(old, part)
            except OSError:
                if self._write(old, part) != self._read(part):
                    raise OSError(f"copia non riuscita di {old.name}")
            os.replace(part, new)
        except BaseException:
            if part.exists():
                part.unlink()
            raise

        self._done += size
        self._show(0)

    def _show(self, extra):
        self.progress.emit(
            int(100 * (self._done + extra) / max(1, self._total))
        )

    def _write(self, old, part):
        digest, done = hashlib.sha256(), 0

        with open(old, "rb") as source, open(part, "wb") as target:
            while True:
                if self.stop:
                    raise MoveCancelled()
                block = source.read(BLOCK)
                if not block:
                    break
                target.write(block)
                digest.update(block)
                done += len(block)
                self._show(done)
            target.flush()
            os.fsync(target.fileno())

        return digest.digest()

    def _read(self, path):
        digest = hashlib.sha256()

        with open(path, "rb") as file:
            for block in iter(lambda: file.read(BLOCK), b""):
                if self.stop:
                    raise MoveCancelled()
                digest.update(block)
        return digest.digest()


class StemFolder:
    """Da unire alla finestra principale."""

    def setup_stem_folder(self):
        self.stem_mover = None
        # Vero se lo spostamento parte appena finisce la separazione in corso.
        self.move_wanted = False
        # File già copiati altrove, da cancellare quando nessuno li legge.
        self.old_stems = set()
        try:
            stored = json.loads(self.settings.value("cartelle_stem", "") or "")
            roots = [Path(str(path)) for path in stored]
        except (TypeError, ValueError):
            roots = []

        self.library.use_stem_roots(roots)
        self.stem_menu = QMenu("Cartella degli stem", self)
        self.stem_menu.aboutToShow.connect(self.fill_stem_menu)

    @property
    def stem_root(self):
        return self.library.stem_roots[0]

    # ---- la cartella c'è? ----

    def stem_folder_ready(self):
        """Falso se sta su un disco scollegato."""
        root = self.stem_root

        if root.is_dir():
            return True
        if self.library.uses_stem_root(root):
            return False
        try:
            root.mkdir(parents=True, exist_ok=True)
            return True
        except OSError:
            return False

    def stems_possible(self, track_id):
        """Falso se rifarli adesso sarebbe uno spreco: basta il disco."""
        return (
            not self.library.stems_offline(track_id)
            and self.stem_folder_ready()
        )

    def report_stem_folder(self):
        offline = [
            root for root in self.library.stem_roots
            if not root.is_dir() and self.library.uses_stem_root(root)
        ]
        if not offline and not self.stem_folder_ready():
            offline = [self.stem_root]

        for root in offline:
            self.say(
                f"Non trovo la cartella degli stem «{root}». Se è su un disco "
                "esterno ricollegalo e riapri l'app; altrimenti scegli "
                "un'altra cartella in Libreria, AGGIUNGI."
            )

    # ---- menu ----

    def fill_stem_menu(self):
        menu = self.stem_menu
        menu.clear()

        def add(text, run, enabled=True):
            action = menu.addAction(text.replace("&", "&&"))
            action.setEnabled(enabled)
            action.triggered.connect(lambda checked=False: run())

        ready = self.stem_folder_ready()
        add(
            f"Adesso: {self.stem_root}" + ("" if ready else " (non c'è)"),
            lambda: None, False
        )
        menu.addSeparator()
        still = not (self.stem_mover or self.move_wanted)
        add("Cambia cartella...", self.choose_stem_folder, still)
        count, size = self._to_move()

        if count:
            add(
                f"Sposta qui i {count} brani separati altrove "
                f"({self._size(size)})" if count > 1 else
                f"Sposta qui il brano separato altrove ({self._size(size)})",
                self.move_stems, still and ready
            )
        if self.stem_root != (DATA_DIR / STEM_FOLDER).resolve():
            add(
                "Torna alla cartella dell'app",
                lambda: self.set_stem_folder(DATA_DIR), still
            )
        add("Apri la cartella", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.stem_root))
        ), ready)

    @staticmethod
    def _size(size):
        return (
            f"{size / 1024 ** 3:.1f} GB".replace(".", ",")
            if size >= 1024 ** 3 else f"{size / 1024 ** 2:.0f} MB"
        )

    def _to_move(self, root=None):
        moves = self.library.stems_to_move(root)
        return len(moves), sum(
            path.stat().st_size for pairs in moves for path in pairs
        )

    # ---- scelta ----

    def choose_stem_folder(self):
        start = self.stem_root.parent
        picked = QFileDialog.getExistingDirectory(
            self, "Dove salvare gli stem", str(start) if start.is_dir() else ""
        )
        if picked:
            self.set_stem_folder(Path(picked))

    def set_stem_folder(self, picked):
        """Dentro la cartella scelta se ne crea una solo per gli stem."""
        picked = Path(picked).resolve()
        root = picked if picked.name == STEM_FOLDER else picked / STEM_FOLDER
        roots = self.library.stem_roots

        if root == roots[0]:
            self.say("Gli stem si salvano già in quella cartella.")
            return
        if any(root in r.parents or r in root.parents for r in roots):
            self.say(
                "Quella cartella sta dentro una già usata per gli stem: "
                "scegline un'altra."
            )
            return

        problem = self._try_folder(picked, root)

        if problem:
            self.say(f"Non posso usare quella cartella: {problem}")
            return

        count, size = self._to_move(root)
        move = self._ask_move(picked, count, size) if count else False

        if move is None:
            return
        try:
            root.mkdir(exist_ok=True)
        except OSError as error:
            self.say(f"Non posso usare quella cartella: {error}")
            return

        self.library.use_stem_roots([root] + roots)
        self.settings.setValue("cartelle_stem", json.dumps(
            [str(path) for path in self.library.stem_roots]
        ))
        self.say(f"D'ora in poi salvo gli stem in «{root}».")
        self.refresh_library()

        if move:
            self.move_stems()
        else:
            self.queue_missing_stems()

    @staticmethod
    def _try_folder(picked, root):
        """Perché non si può scrivere lì; vuoto se va bene."""
        try:
            with tempfile.TemporaryFile(
                dir=str(root if root.is_dir() else picked)
            ) as file:
                file.write(b"prova")
        except OSError as error:
            return error.strerror or str(error)
        return ""

    def _ask_move(self, picked, count, size):
        """Vero: sposta. Falso: lascia dove sono. None: annullato."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Cartella degli stem")
        text = (
            f"I nuovi stem andranno in:\n{picked}\n\n"
            + (f"Hai già {count} brani separati" if count > 1
               else "Hai già un brano separato")
            + f" altrove ({self._size(size)})."
        )
        same_disk = any(
            root.is_dir() and root.stat().st_dev == picked.stat().st_dev
            for root in self.library.stem_roots
        )
        fits = same_disk or (
            shutil.disk_usage(picked).free > size + MIN_FREE_BYTES
        )
        if fits:
            text += (
                " Li sposto nella cartella nuova? Intanto puoi suonare. "
                "Se li lasci dove sono, continuano a funzionare."
            )
        else:
            text += (
                " Lì non c'è abbastanza spazio per spostarli: restano dove "
                "sono e continuano a funzionare."
            )
        box.setText(text)
        yes = (
            box.addButton("Sposta", QMessageBox.ButtonRole.AcceptRole)
            if fits else None
        )
        leave = box.addButton(
            "Lascia lì", QMessageBox.ButtonRole.DestructiveRole
        )
        no = box.addButton("Annulla", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(yes or leave)
        box.setEscapeButton(no)
        box.exec()
        clicked = box.clickedButton()
        return (
            True if yes and clicked is yes
            else False if clicked is leave else None
        )

    # ---- spostamento ----

    def move_stems(self):
        self.move_wanted = True

        if self.stem_worker:
            self.say(
                "Finisco di separare il brano in corso, poi sposto gli stem."
            )
        else:
            self.start_next_stems()

    def start_move(self):
        """Avvia lo spostamento richiesto. Vero se è partito."""
        if not self.move_wanted:
            return False

        self.move_wanted = False
        moves = self.library.stems_to_move()

        if not moves:
            return False

        self.stem_mover = MoveWorker(moves)
        self.stem_mover.progress.connect(self.stem_progress.setValue)
        self.stem_mover.moved.connect(self.on_stems_moved)
        self.stem_mover.finished_move.connect(self.on_move_finished)
        self.stem_progress.setRange(0, 100)
        self.stem_progress.setValue(0)
        self.stem_mover.start(QThread.Priority.LowPriority)
        self.update_stem_progress()
        return True

    def on_stems_moved(self, moved):
        unused = self.library.stems_moved(moved)
        self.old_stems |= set(moved) | unused
        self.clean_old_stems()

    def on_move_finished(self, count, error):
        self.stem_mover.wait()
        self.stem_mover = None

        if error:
            self.say(
                f"Lo spostamento degli stem si è fermato: {error}. Quelli "
                "non spostati sono ancora al loro posto e funzionano."
            )
        elif count:
            self.say(
                "Ho spostato gli stem di un brano nella cartella nuova."
                if count == 1 else
                f"Ho spostato gli stem di {count} brani nella cartella nuova."
            )

        if not self.start_next_stems():
            self.update_stem_progress()
            self.refresh_library()
        self.queue_missing_stems()

    def clean_old_stems(self, closing=False):
        """Toglie i vecchi file; se qualcuno li legge riprova dopo."""
        if not self.old_stems:
            return

        busy = not closing and (
            self.load_workers or self.analysis_worker or self._trial_loads
        )
        if not busy:
            self.library.delete_stem_files(self.old_stems)
            self.old_stems = {p for p in self.old_stems if p.exists()}
        if self.old_stems and not closing:
            QTimer.singleShot(3000, self.clean_old_stems)

    def close_stem_folder(self):
        """Alla chiusura: segna ciò che è già stato spostato."""
        self.move_wanted = False

        if self.stem_mover:
            self.stem_mover.stop = True
            self.stem_mover.wait()
            QCoreApplication.sendPostedEvents(self)
        self.clean_old_stems(True)
