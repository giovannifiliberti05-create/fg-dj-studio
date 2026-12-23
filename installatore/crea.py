"""
Crea l'installatore completo, l'aggiornamento leggero e la loro descrizione.

    python installatore/crea.py ["Novità di questa versione"] [--leggero] [--mac]

Prima si cambia il numero in versione.py. "--leggero" non rifà quello
completo (serve quando librerie e modello sono gli stessi) e lascia nella
descrizione quello già creato. "--mac" fa arrivare l'avviso anche a chi usa
il Mac: solo se nella stessa release si carica il .dmg con questo numero di
versione. Non pubblica niente.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys

from pathlib import Path


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent
# python e modello già pronti, presi dalla versione portatile.
ENGINE = Path(os.environ.get("FGDJ_MOTORE", "D:/DJ/FG DJ STUDIO Portable"))
OUT = Path(os.environ.get("FGDJ_USCITA", HERE / "pronti"))
INNO = Path(os.environ["LOCALAPPDATA"]) / "Programs/Inno Setup 6/ISCC.exe"
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
# Solo questi: i dati personali non devono mai finire nell'installatore.
SKIP = {"dj_visuals.py", "stem_worker.py"}
FULL, LIGHT = "Installa-FG-DJ-STUDIO.exe", "FG-DJ-STUDIO-aggiornamento.exe"


def readme():
    text = (SOURCE / "README.txt").read_text(encoding="utf-8")
    start = text[:text.index("REQUISITI")]
    use = text[text.index("PRIMO USO"):text.index("FILE\n- ")]
    rest = text[text.index("VOTI, PROVE"):]
    use = use.replace(
        "nella\ncartella \"ollama\" dell'app", "nella\ncartella dei dati"
    )
    text = start + """REQUISITI
- Windows 10 o 11 a 64 bit, uscita audio, circa 2 GB liberi
  (piu' circa 150 MB per ogni brano separato in stem)
- Internet serve solo per gli aggiornamenti e per scaricare la chat AI
La libreria parte vuota: aggiungere i propri brani.

AGGIORNAMENTI
All'avvio l'app avvisa se c'e' una versione nuova. In chat: "aggiorna".
Libreria, scalette e memoria stanno in %LOCALAPPDATA%\\FG DJ STUDIO e non
vengono toccate.

""" + use + rest
    return text.replace(
        "eseguire install_ai.bat",
        'aprire "Installa chat AI" dal menu Start'
    ).replace(
        "install_ai.bat", '"Installa chat AI" dal menu Start'
    )


def prepare(folder):
    if folder.exists():
        shutil.rmtree(folder)

    app = folder / "app"
    app.mkdir(parents=True)

    for file in SOURCE.glob("*.py"):
        if file.name not in SKIP:
            shutil.copyfile(file, app / file.name)

    (app / "assets").mkdir()

    for name in ("logo.ico", "logo.png"):
        shutil.copyfile(SOURCE / "assets" / name, app / "assets" / name)

    (app / "installato.txt").write_text(
        "Versione installata: i dati stanno in un'altra cartella.\n",
        encoding="utf-8"
    )
    (app / "install_ai.bat").write_bytes(
        (SOURCE / "install_ai.bat").read_bytes().replace(
            b"Avvia start.bat", b"Avvia FG DJ STUDIO"
        )
    )
    (folder / "LEGGIMI.txt").write_bytes(
        readme().replace("\n", "\r\n").encode("utf-8-sig")
    )
    subprocess.run([
        CSC, "/nologo", "/target:winexe", "/platform:x64",
        "/r:System.Windows.Forms.dll",
        f"/win32icon:{app / 'assets' / 'logo.ico'}",
        f"/out:{folder / 'FG DJ STUDIO.exe'}", str(HERE / "lancia.cs")
    ], check=True)


def package(name, light, version, folder):
    command = [
        str(INNO), "/Q", f"/DVersione={version}", f"/DMotore={ENGINE}",
        f"/DPreparati={folder}", f"/DUscita={OUT}"
    ] + (["/DLeggero"] if light else []) + [str(HERE / "fgdj.iss")]
    subprocess.run(
        command, check=True,
        creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS
    )
    path = OUT / name
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"file": name, "sha256": digest, "byte": path.stat().st_size}


def main():
    options = [a for a in sys.argv[1:] if a.startswith("--")]
    news = " ".join(a for a in sys.argv[1:] if not a.startswith("--"))
    values = {}
    exec((SOURCE / "versione.py").read_text(encoding="utf-8"), values)
    version = values["VERSION"]
    OUT.mkdir(parents=True, exist_ok=True)
    folder = OUT / "_preparati"
    prepare(folder)
    described = OUT / "aggiornamento.json"
    result = {
        "versione": version, "motore": values["RUNTIME"], "novita": news,
        "app": package(LIGHT, True, version, folder)
    }

    if "--leggero" in options:
        old = json.loads(described.read_text(encoding="utf-8"))
        if old["motore"] != values["RUNTIME"]:
            raise SystemExit("Il motore è cambiato: serve quello completo.")
        result["completo"] = old["completo"]
    else:
        result["completo"] = package(FULL, False, version, folder)

    if "--mac" in options:
        # Sul Mac l'app avvisa e apre la pagina: niente file da controllare.
        result["mac"] = {"versione": version, "novita": news}

    described.write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    shutil.rmtree(folder)

    for path in sorted(OUT.iterdir()):
        print(path.name, round(path.stat().st_size / 1e6, 1), "MB")


main()
