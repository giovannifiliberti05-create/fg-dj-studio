"""
Aggiornamenti della versione installata. All'avvio si legge un piccolo file
su GitHub: se c'è una versione più nuova l'app la propone. Il file scaricato
si usa solo se è identico a quello pubblicato (impronta SHA-256).
"""

import ctypes
import hashlib
import json
import re
import ssl
import subprocess
import sys
import threading
import urllib.request

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from percorsi import DATA_DIR, INSTALLED
from sistema import MAC
from versione import RUNTIME, UPDATE_REPO, VERSION


MANIFEST = "aggiornamento.json"
MAX_MANIFEST = 200_000
MUTEX = "FGDJSTUDIO-aperto"
_mutex = None


class UpdateError(Exception):
    pass


def mark_running():
    """Dice all'installatore che l'app è aperta: aspetta che si chiuda."""
    global _mutex

    if sys.platform == "win32":
        create = ctypes.windll.kernel32.CreateMutexW
        create.restype = ctypes.c_void_p
        _mutex = create(None, False, MUTEX)


def number(text):
    if not re.fullmatch(r"\d+(\.\d+){0,3}", str(text)):
        raise UpdateError(f"numero di versione non valido: {text}")
    parts = [int(part) for part in str(text).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def base_url():
    return f"https://github.com/{UPDATE_REPO}/releases/latest/download/"


def _trusted():
    """Certificati di Windows più quelli dell'app: i primi a volte mancano."""
    context = ssl.create_default_context()

    try:
        import certifi
        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return context


def _open(address, timeout):
    request = urllib.request.Request(
        address, headers={"User-Agent": "FG-DJ-STUDIO"}
    )
    return urllib.request.urlopen(
        request, timeout=timeout, context=_trusted()
    )


def find_update():
    """La versione più nuova da installare, o None."""
    with _open(base_url() + MANIFEST, 15) as answer:
        data = json.loads(answer.read(MAX_MANIFEST).decode("utf-8"))

    if MAC:
        data = data.get("mac")

        # Versioni uscite solo per Windows.
        if not data:
            return None

    version = data["versione"]

    if number(version) <= number(VERSION):
        return None
    if MAC:
        return {"version": version, "news": str(data.get("novita", ""))}

    package = data["app" if data["motore"] == RUNTIME else "completo"]
    name, digest = str(package["file"]), str(package["sha256"]).lower()

    if not re.fullmatch(r"[\w.-]+\.exe", name) or not re.fullmatch(
        r"[0-9a-f]{64}", digest
    ):
        raise UpdateError("descrizione dell'aggiornamento non valida")

    return {
        "version": version, "file": name, "sha256": digest,
        "size": int(package["byte"]), "news": str(data.get("novita", ""))
    }


def download(update, progress, stop):
    """Scarica e controlla l'aggiornamento; restituisce il file pronto."""
    folder = DATA_DIR / "aggiornamento"
    folder.mkdir(exist_ok=True)

    for old in folder.glob("*"):
        if old.suffix in (".exe", ".parte"):
            try:
                old.unlink()
            except OSError:
                pass

    part = folder / (update["file"] + ".parte")
    digest, done = hashlib.sha256(), 0

    with _open(base_url() + update["file"], 30) as answer:
        with open(part, "wb") as file:
            while True:
                block = answer.read(1 << 18)
                if stop.is_set():
                    raise UpdateError("annullato")
                if not block:
                    break
                done += len(block)
                if done > update["size"]:
                    break
                digest.update(block)
                file.write(block)
                progress(done)

    if done != update["size"] or digest.hexdigest() != update["sha256"]:
        part.unlink()
        raise UpdateError("il file scaricato non è integro")

    ready = folder / update["file"]
    part.replace(ready)
    return ready


class Updater(QObject):
    found = Signal(object, bool)
    advanced = Signal(int)
    finished = Signal(object, str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.update = None
        self.busy = False
        self.stop = threading.Event()
        self.dialog = None
        self.found.connect(self._on_found)
        self.advanced.connect(self._on_advanced)
        self.finished.connect(self._on_finished)

    @property
    def active(self):
        return INSTALLED and bool(UPDATE_REPO)

    def check(self, asked=False):
        """asked: l'ha chiesto l'utente, quindi si risponde comunque."""
        if not self.active or self.busy:
            return

        self.busy = True

        def work():
            try:
                self.found.emit(find_update(), asked)
            except Exception:
                # Senza internet, o con GitHub irraggiungibile, si va avanti.
                self.found.emit(False, asked)

        threading.Thread(target=work, daemon=True).start()

    def _on_found(self, update, asked):
        self.busy = False

        if update is False:
            if asked:
                self.window.say(
                    "Non riesco a controllare gli aggiornamenti: guarda la "
                    "connessione e riprova."
                )
            return
        if not update:
            if asked:
                self.window.say(f"Hai già l'ultima versione, la {VERSION}.")
            return

        self.update = update

        if any(self.window.engine.playing):
            self.window.say(
                f"È uscita la versione {update['version']}. Per non fermare "
                "la musica non la installo ora: a musica ferma scrivi "
                "«aggiorna», oppure te la propongo al prossimo avvio."
            )
            return
        self.propose()

    def propose(self):
        update = self.update
        box = QMessageBox(self.window)
        box.setWindowTitle("Aggiornamento")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            f"È uscita la versione {update['version']} (tu hai la {VERSION})."
            + (f"\n\n{update['news']}" if update["news"] else "")
            + (
                "\n\nSi apre la pagina per scaricarla: chiudi l'app e "
                "trascina quella nuova in Applicazioni. "
                if MAC else
                f"\n\nSi scaricano circa {max(1, round(update['size'] / 1e6))}"
                " MB, poi l'app si riavvia. "
            )
            + "Libreria e scalette restano come sono."
        )
        now = box.addButton("Aggiorna ora", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Più tardi", QMessageBox.ButtonRole.RejectRole)
        box.exec()

        if box.clickedButton() is now and MAC:
            QDesktopServices.openUrl(QUrl(
                f"https://github.com/{UPDATE_REPO}/releases/latest"
            ))
        elif box.clickedButton() is now:
            self.begin()

    def begin(self):
        if self.busy:
            return

        self.busy = True
        self.stop.clear()
        self.dialog = QProgressDialog(
            "Scarico l'aggiornamento...", "Annulla", 0, 100, self.window
        )
        self.dialog.setWindowTitle("Aggiornamento")
        self.dialog.setAutoClose(False)
        self.dialog.setAutoReset(False)
        self.dialog.setMinimumDuration(0)
        self.dialog.canceled.connect(self.stop.set)
        self.dialog.setValue(0)
        update = self.update

        def progress(done):
            self.advanced.emit(int(done * 100 / max(1, update["size"])))

        def work():
            try:
                self.finished.emit(download(update, progress, self.stop), "")
            except Exception as error:
                self.finished.emit(None, str(error) or "errore sconosciuto")

        threading.Thread(target=work, daemon=True).start()

    def _on_advanced(self, percent):
        if self.dialog and not self.stop.is_set():
            self.dialog.setValue(min(100, percent))

    def _on_finished(self, path, error):
        self.busy = False
        self.dialog.canceled.disconnect()
        self.dialog.close()
        self.dialog = None

        if self.stop.is_set():
            return
        if error:
            self.window.say(
                f"Aggiornamento non riuscito ({error}). Resta la versione "
                f"{VERSION}: riprova più tardi scrivendo «aggiorna»."
            )
            return
        self.install(path)

    def install(self, path):
        """Avvia l'installatore, che aspetta la chiusura e riapre l'app."""
        try:
            subprocess.Popen(
                [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                 "/RIAVVIA=1"],
                cwd=str(path.parent), close_fds=True
            )
        except OSError as error:
            self.window.say(f"Non riesco ad avviare l'aggiornamento: {error}")
            return
        self.window.close()


class UpdateControls:
    """Da unire alla finestra principale."""

    def setup_updates(self):
        self.updater = Updater(self)
        # Poco dopo l'avvio, a finestra già pronta.
        QTimer.singleShot(4000, self.updater.check)

    def cmd_updates(self):
        if not self.updater.active:
            return (
                f"Questa è la versione {VERSION}. Gli aggiornamenti "
                "automatici ci sono solo nell'app installata."
            )
        self.updater.check(asked=True)
        return f"Hai la versione {VERSION}: controllo se ce n'è una nuova..."
