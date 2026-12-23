#!/bin/bash
# Crea FG DJ STUDIO.app e il file .dmg. Da eseguire su un Mac Apple Silicon.
set -euo pipefail
QUI="$(cd "$(dirname "$0")" && pwd)"
SORGENTE="$(cd "$QUI/../.." && pwd)"
LAVORO="${1:-$SORGENTE/costruzione}"
APP="$LAVORO/FG DJ STUDIO.app"
RISORSE="$APP/Contents/Resources"
VERSIONE="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$SORGENTE/versione.py")"
PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.11.18%2B20261215-aarch64-apple-darwin-install_only.tar.gz"

[ "$(uname -m)" = arm64 ] || { echo "Serve un Mac Apple Silicon"; exit 1; }
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RISORSE/app/assets"

# Python e librerie. I file compilati si creano alla fine, tutti insieme.
export PYTHONDONTWRITEBYTECODE=1
curl -fsSL --retry 3 "$PYTHON_URL" | tar -xz -C "$RISORSE"
PY="$RISORSE/python/bin/python3"
"$PY" -m pip install --quiet --no-compile --disable-pip-version-check -r "$QUI/requisiti.txt"

# Programma: solo questi file, mai dati personali
for f in "$SORGENTE"/*.py; do
    case "$(basename "$f")" in dj_visuals.py|stem_worker.py) ;; *) cp "$f" "$RISORSE/app/" ;; esac
done
cp "$SORGENTE/assets/logo.png" "$SORGENTE/assets/logo.ico" "$SORGENTE"/assets/freccia*.png "$RISORSE/app/assets/"
echo "Versione installata: i dati stanno in un'altra cartella." > "$RISORSE/app/installato.txt"

# Modello che separa i brani
TORCH_HOME="$RISORSE/app/modello" "$PY" -c "from demucs.pretrained import get_model; get_model('htdemucs')"

# Parti che non servono
rm -rf "$RISORSE/python/share" "$RISORSE/python/include"
QT="$("$PY" -c 'import os, PySide6; print(os.path.dirname(PySide6.__file__))')"
rm -rf "$QT"/*.app "$QT/Qt/qml" "$QT/Qt/translations" "$QT/Qt/libexec" "$QT/include" "$QT/typesystems" "$QT/glue"
find "$RISORSE/python" -type d \( -name tests -o -name test \) -path "*/numba/*" -prune -exec rm -rf {} +

# I comandi delle librerie e i file compilati contengono la cartella di chi
# costruisce, quindi il suo nome utente: via i primi, accorciata nei secondi.
find "$RISORSE/python/bin" ! -type d \( ! -name "python*" -o -name "*-config" \) -delete
find "$RISORSE" -type d -name __pycache__ -prune -exec rm -rf {} +
"$PY" -m compileall -q -j 0 -s "$RISORSE" "$RISORSE" >/dev/null || true
if LC_ALL=C /usr/bin/grep -rlaF "$LAVORO/" "$APP"; then
    echo "Questi file contengono la cartella di costruzione"; exit 1
fi

# Icona
ICONE="$LAVORO/logo.iconset"
mkdir -p "$ICONE"
for n in 16 32 128 256 512; do
    sips -z $n $n "$SORGENTE/assets/logo.png" --out "$ICONE/icon_${n}x${n}.png" >/dev/null
    sips -z $((n * 2)) $((n * 2)) "$SORGENTE/assets/logo.png" --out "$ICONE/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns "$ICONE" -o "$RISORSE/logo.icns"

clang -O2 -arch arm64 -mmacosx-version-min=13.0 "$QUI/lancia.c" -o "$APP/Contents/MacOS/FG DJ STUDIO"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>FG DJ STUDIO</string>
<key>CFBundleDisplayName</key><string>FG DJ STUDIO</string>
<key>CFBundleIdentifier</key><string>studio.fgdj.app</string>
<key>CFBundleExecutable</key><string>FG DJ STUDIO</string>
<key>CFBundleIconFile</key><string>logo</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VERSIONE</string>
<key>CFBundleVersion</key><string>$VERSIONE</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
P

# Firma locale, gratuita: senza, Apple Silicon non avvia l'app.
find "$RISORSE/python" -type f \( -name "*.so" -o -name "*.dylib" \) -print0 | xargs -0 -n 50 codesign --force -s - 2>/dev/null
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP" && echo "firma locale ok"

# Immagine da scaricare: finestra con freccia e istruzioni. dmgbuild serve
# solo qui e resta nella cartella di lavoro, fuori dall'app.
STRUMENTI="$LAVORO/strumenti"
"$PY" -m pip install --quiet --disable-pip-version-check --no-compile --upgrade \
    --target "$STRUMENTI" dmgbuild==1.6.5 ds_store==1.3.1 mac_alias==2.2.2
"$PY" "$QUI/sfondo.py" "$STRUMENTI"
chmod +x "$QUI/Installa chat AI.command"
rm -f "$LAVORO/FG-DJ-STUDIO-Mac.dmg"
PYTHONPATH="$STRUMENTI" "$PY" -m dmgbuild -s "$QUI/finestra.py" \
    -D app="$APP" -D qui="$QUI" -D sfondo="$STRUMENTI/sfondo.png" \
    "FG DJ STUDIO" "$LAVORO/FG-DJ-STUDIO-Mac.dmg" >/dev/null
codesign --verify --deep --strict "$APP"
du -sh "$APP" "$LAVORO/FG-DJ-STUDIO-Mac.dmg"
