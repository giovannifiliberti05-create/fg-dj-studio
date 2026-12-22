"""
Analisi musicale in un processo a parte, a bassa priorità: la musica continua
a suonare senza interruzioni.

Lo stesso processo analizza tutti i brani in coda, perché l'avvio delle
librerie richiede parecchi secondi. Domande e risposte sono righe JSON.
"""

import json
import os
import subprocess
import sys
import threading

from pathlib import Path

from stem_separator import kill_process


MARK = "RISULTATO "


class AnalysisCancelled(Exception):
    """L'analisi è stata annullata (per esempio chiudendo l'app)."""


class AnalysisProcess:

    def __init__(self):
        self._process = None
        self._cancelled = False
        self._lock = threading.Lock()

    def _start(self):
        environment = dict(
            os.environ,
            OMP_NUM_THREADS="2",
            MKL_NUM_THREADS="2",
            OPENBLAS_NUM_THREADS="2"
        )
        self._process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve())],
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="ascii",
            errors="replace",
            creationflags=(
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            )
        )

    def analyze(self, path, stems=None):
        """Analizza un brano e aspetta il risultato (da un thread)."""
        with self._lock:
            if self._cancelled:
                raise AnalysisCancelled()

            if not self._process or self._process.poll() is not None:
                self._start()

            process = self._process

            try:
                process.stdin.write(
                    json.dumps({"path": str(path), "stems": stems}) + "\n"
                )
                process.stdin.flush()
            except OSError:
                pass

            for line in process.stdout:
                if line.startswith(MARK):
                    answer = json.loads(line[len(MARK):])

                    if answer.get("error"):
                        raise RuntimeError(answer["error"])

                    return answer["analysis"]

            process.wait()

            if self._cancelled:
                raise AnalysisCancelled()

            raise RuntimeError("l'analisi si è interrotta.")

    def finish(self):
        """Coda finita: il processo si chiude da solo e libera memoria."""
        process, self._process = self._process, None

        if process:
            try:
                process.stdin.close()
            except OSError:
                pass

    def cancel(self):
        self._cancelled = True

        if self._process:
            kill_process(self._process)


def serve():
    """Lato processo: una riga JSON per brano, finché l'app è aperta."""
    from ai_analyzer import analyze_track

    for line in sys.stdin:
        request = json.loads(line)

        try:
            answer = {
                "analysis": analyze_track(request["path"], request["stems"])
            }
        except Exception as error:
            answer = {"error": str(error) or "file non leggibile"}

        print(MARK + json.dumps(answer), flush=True)


if __name__ == "__main__":
    serve()
