"""
Separazione di un brano in voce, batteria, basso e strumenti con Demucs.

Demucs gira in un processo a parte, a bassa priorità: la musica continua a
suonare senza interruzioni e la separazione si può annullare. I file finiscono
nella cartella definitiva solo quando ci sono tutti.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import threading

from collections import deque
from pathlib import Path

import soundfile as sf

from percorsi import DATA_DIR
from sistema import LOW_PRIORITY, MAC, kill_tree, quiet


STEM_NAMES = ("vocals", "drums", "bass", "other")
MIN_FREE_BYTES = 2 * 1024 ** 3


class SeparationCancelled(Exception):
    """La separazione è stata annullata (per esempio chiudendo l'app)."""


def kill_process(process):
    """Chiude un processo avviato dall'app, figli compresi."""
    kill_tree(process)


class StemSeparator:

    STEM_NAMES = STEM_NAMES

    def __init__(
        self,
        output_dir=DATA_DIR / "separated_stems",
        model="htdemucs"
    ):
        self.output_dir = Path(output_dir).resolve()
        self.model = model
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._process = None
        self._cancelled = False

    # ==================================================
    # CARTELLE
    # ==================================================

    @staticmethod
    def _safe_name(text):
        return re.sub(r"[^a-zA-Z0-9_-]", "_", str(text)) or "track"

    def _job_dir(self, source, track_id=None):
        """
        Titolo leggibile più un pezzo dell'identificativo: due file con lo
        stesso nome in cartelle diverse non si scambiano gli stem.
        """
        name = self._safe_name(source.stem)[:60]

        if track_id:
            name += "_" + self._safe_name(track_id)[:10]

        return self.output_dir / name

    def _read_stems(self, folder):
        """I quattro stem in una cartella, oppure None."""
        stems = {}

        for name in self.STEM_NAMES:
            path = folder / f"{name}.wav"

            try:
                if path.stat().st_size <= 44:
                    return None
            except OSError:
                return None

            stems[name] = str(path.resolve())

        return stems

    def _find_previous(self, source):
        """Stem creati dalle versioni precedenti, riconosciuti dal nome."""
        folder = (
            self.output_dir / self._safe_name(source.stem)[:120]
            / self.model / source.stem
        )
        stems = self._read_stems(folder)

        if not stems:
            return None

        try:
            difference = abs(
                sf.info(stems["vocals"]).duration
                - sf.info(str(source)).duration
            )
        except (RuntimeError, OSError):
            return None

        # Stesso nome ma durata diversa: è un altro brano.
        return stems if difference < 0.2 else None

    def get_stems(self, file_path, track_id=None):
        source = Path(file_path).resolve()
        return (
            self._read_stems(self._job_dir(source, track_id))
            or self._find_previous(source)
        )

    # ==================================================
    # DEMUCS
    # ==================================================

    @staticmethod
    def uses_gpu():
        """
        Vero se PyTorch è installato con il supporto NVIDIA. Non importa
        torch: caricarlo qui dentro farebbe saltare l'audio.
        """
        spec = importlib.util.find_spec("torch")

        if not spec or not spec.origin:
            return False

        try:
            version = (Path(spec.origin).parent / "version.py").read_text(
                encoding="utf-8"
            )
        except OSError:
            return False

        return bool(re.search(r"^cuda.*=\s*['\"]", version, re.MULTILINE))

    @staticmethod
    def _write_input(source, folder):
        """
        Converte il brano in WAV con lo stesso lettore del motore audio:
        gli stem risultano allineati al campione con l'originale.
        """
        target = folder / "brano.wav"

        try:
            with sf.SoundFile(str(source)) as audio:
                with sf.SoundFile(
                    str(target), "w", audio.samplerate,
                    min(audio.channels, 2), "PCM_24"
                ) as output:
                    for block in audio.blocks(
                        262144, dtype="float32", always_2d=True
                    ):
                        output.write(block[:, :2])
        except (RuntimeError, OSError):
            # Formato che soundfile non legge (m4a): ci pensa Demucs.
            target.unlink(missing_ok=True)

            if MAC and subprocess.run(
                ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI24",
                 str(source), str(target)],
                capture_output=True, check=False
            ).returncode == 0:
                return target
            return source

        return target

    def _run_demucs(self, audio_path, folder, device, progress):
        command = [
            sys.executable, "-m", "demucs",
            "-n", self.model,
            "-d", device,
            "-o", str(folder),
            "--filename", "{stem}.{ext}",
            str(audio_path)
        ]
        # Lascia sempre qualche core libero per la musica e l'interfaccia.
        threads = str(max(1, (os.cpu_count() or 4) // 2 - 1))
        environment = dict(
            os.environ,
            OMP_NUM_THREADS=threads,
            MKL_NUM_THREADS=threads,
            PYTHONIOENCODING="utf-8",
            # Sul Mac: ciò che la GPU non sa fare lo fa il processore.
            PYTORCH_ENABLE_MPS_FALLBACK="1"
        )
        process = subprocess.Popen(
            quiet(command),
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            creationflags=LOW_PRIORITY
        )
        self._process = process

        if self._cancelled:
            kill_process(process)

        tail = deque(maxlen=40)

        while True:
            data = process.stdout.read(512)

            if not data:
                break

            text = data.decode("utf-8", errors="replace")
            tail.append(text)
            percent = re.findall(r"(\d+)%\|", text)

            if percent and progress:
                progress(int(percent[-1]))

        code = process.wait()
        process.stdout.close()
        self._process = None

        if self._cancelled:
            raise SeparationCancelled()

        if code != 0:
            details = "".join(tail).strip()[-400:]

            if "No module named" in details:
                details = (
                    "manca un componente di Demucs, esegui install.bat.\n"
                    + details
                )

            raise RuntimeError(details or "errore sconosciuto di Demucs")

        # Con --filename gli stem stanno direttamente in <modello>/.
        stems = self._read_stems(folder / self.model)

        if not stems:
            raise RuntimeError("Demucs non ha prodotto tutti gli stem.")

        return stems

    def cancel(self):
        """Interrompe la separazione in corso, da qualunque thread."""
        self._cancelled = True
        process = self._process

        if process:
            kill_process(process)

    # ==================================================
    # SEPARAZIONE
    # ==================================================

    def separate(self, file_path, track_id=None, progress_callback=None):
        """
        Restituisce i percorsi dei quattro stem. "progress_callback" riceve
        la percentuale completata.
        """
        source = Path(file_path).resolve()

        if not source.is_file():
            raise FileNotFoundError(f"Brano non trovato: {source}")

        with self._lock:
            ready = self.get_stems(source, track_id)

            if ready:
                return ready

            if shutil.disk_usage(self.output_dir).free < MIN_FREE_BYTES:
                raise RuntimeError(
                    "spazio su disco insufficiente (servono almeno 2 GB)."
                )

            final = self._job_dir(source, track_id)
            work = self.output_dir / ("_in_corso_" + final.name)

            if work.exists():
                shutil.rmtree(work)

            work.mkdir(parents=True)

            try:
                audio_path = self._write_input(source, work)
                devices = ["cpu"]

                if MAC:
                    devices.insert(0, "mps")
                elif self.uses_gpu():
                    devices.insert(0, "cuda")

                for device in devices:
                    try:
                        self._run_demucs(
                            audio_path, work, device, progress_callback
                        )
                        break
                    except RuntimeError:
                        # Memoria video piena o driver vecchi: usa la CPU.
                        if device == devices[-1]:
                            raise

                if final.exists():
                    # Resti incompleti: gli stem interi sono già esclusi.
                    shutil.rmtree(final)

                os.replace(work / self.model, final)
            finally:
                shutil.rmtree(work, ignore_errors=True)

            return self._read_stems(final)
