"""Prova sul Mac di GitHub: suoni creati qui, separazione e analisi vere."""

import subprocess
import sys
import time

from pathlib import Path

sys.path.insert(0, ".")

import numpy as np
import soundfile as sf

from analysis_process import AnalysisProcess
from music_library import MusicLibrary
from percorsi import DATA_DIR
from stem_separator import StemSeparator


def song(path, bpm, root, seconds=60, rate=44100):
    """Cassa, piatti, basso e accordi: abbastanza per tempo e tonalità."""
    t = np.arange(seconds * rate) / rate
    beat = 60 / bpm
    phase = t % beat
    kick = np.sin(2 * np.pi * 55 * phase) * np.exp(-phase * 18)
    off = (t + beat / 2) % beat
    hat = np.random.default_rng(1).normal(size=t.size) * np.exp(-off * 60)
    bass = np.sin(2 * np.pi * root / 2 * t) * (phase > beat / 4)
    chord = sum(np.sin(2 * np.pi * root * k * t) for k in (2, 2.5198, 2.9966))
    mix = 0.5 * kick + 0.08 * hat + 0.2 * bass + 0.05 * chord
    sf.write(str(path), np.column_stack((mix, mix)).astype("float32"), rate)


folder = Path(sys.argv[1])
folder.mkdir(parents=True, exist_ok=True)
files = [folder / "Prova Uno.wav", folder / "Prova Due.m4a"]
song(files[0], 124, 110)
song(folder / "due.wav", 126, 98)
subprocess.run(["/usr/bin/afconvert", "-f", "m4af", "-d", "aac",
                str(folder / "due.wav"), str(files[1])], check=True)

print("dati in", DATA_DIR)
separator, analysis = StemSeparator(), AnalysisProcess()
library = MusicLibrary()

for file, bpm in zip(files, (124, 126)):
    track = library.add_track(file)
    start = time.time()
    stems = separator.separate(file, track["id"])
    levels = {n: round(float(np.abs(sf.read(p)[0]).max()), 3)
              for n, p in stems.items()}
    print(file.name, "separato in", round(time.time() - start), "s", levels)
    assert levels["drums"] > 0.05, "batteria muta"
    result = analysis.analyze(file, stems)
    library.update_stems(track["id"], stems)
    library.update_analysis(track["id"], result)
    print("  bpm", result["bpm"], "tonalità", result.get("key"))
    assert abs(result["bpm"] - bpm) < 1, "tempo sbagliato"
    # La cassa cade a ogni multiplo del beat, il piatto a metà.
    place = result["grid"]["first_downbeat"] * bpm / 60 % 1
    assert min(place, 1 - place) < 0.15, "griglia fuori dalla cassa"

analysis.finish()
print("PROVA RIUSCITA")
