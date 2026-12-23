"""Differenze tra Windows e Mac, tutte in un posto solo."""

import subprocess
import sys


MAC = sys.platform == "darwin"

# Caratteri del sistema: quello normale e quello a larghezza fissa.
FONT = ".AppleSystemUIFont" if MAC else "Segoe UI"
MONO = "Menlo" if MAC else "Consolas"

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = NO_WINDOW | getattr(
    subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0
)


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
