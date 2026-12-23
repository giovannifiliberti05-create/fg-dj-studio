"""
Dove stanno i file. Nella versione installata (c'è "installato.txt" accanto
al programma) i dati di chi usa l'app stanno in una cartella a parte, che
aggiornamenti e disinstallazione non toccano. Altrimenti stanno qui.
"""

import os
import sys

from pathlib import Path


APP_DIR = Path(__file__).resolve().parent
INSTALLED = (APP_DIR / "installato.txt").is_file()


def _data_dir():
    chosen = os.environ.get("FGDJ_DATI")

    if chosen:
        return Path(chosen)
    if INSTALLED and sys.platform == "darwin":
        return Path.home() / "Library/Application Support/FG DJ STUDIO"
    if INSTALLED:
        base = os.environ.get("LOCALAPPDATA")
        return (
            Path(base) if base else Path.home() / "AppData" / "Local"
        ) / "FG DJ STUDIO"
    return APP_DIR


DATA_DIR = _data_dir().resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
