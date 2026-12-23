"""Differenze tra Windows e Mac, tutte in un posto solo."""

import subprocess
import sys


MAC = sys.platform == "darwin"

# Caratteri del sistema: quello normale e quello a larghezza fissa.
FONT = ".AppleSystemUIFont" if MAC else "Segoe UI"
MONO = "Menlo" if MAC else "Consolas"
# Pulsanti degli stem: il carattere del Mac è un po' più largo.
STEM_WIDTH = 76 if MAC else 70

# Riserva dell'uscita audio. Sul Mac "high" vale solo 38 ms: se il programma
# si ferma un attimo la musica salta. Con questo valore diventa circa 110 ms.
LATENCY = 0.1 if MAC else "high"

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = NO_WINDOW | getattr(
    subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0
)


def to_wav(source, target):
    """
    Converte in WAV i formati che soundfile non legge (m4a), con il lettore
    del Mac. Falso se non si può: su Windows sempre.
    """
    return MAC and subprocess.run(
        ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI24",
         str(source), str(target)],
        capture_output=True, check=False
    ).returncode == 0


def quiet(command):
    """Comando da avviare a bassa priorità (su Windows ci pensa il flag)."""
    return ["/usr/bin/nice", "-n", "10"] + command if MAC else command


def kill_tree(process):
    """Chiude un processo avviato dall'app, figli compresi."""
    if process.poll() is not None:
        return

    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True, check=False, creationflags=NO_WINDOW
        )
        return

    # Con SIGTERM anche Ollama chiude da sé il processo del modello.
    process.terminate()

    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()
