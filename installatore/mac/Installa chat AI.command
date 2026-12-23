#!/bin/bash
# Scarica Ollama e il modello della chat nella cartella dei dati dell'app.
set -e
DATI="$HOME/Library/Application Support/FG DJ STUDIO"
VERSIONE="v0.40.25"
export OLLAMA_HOST="127.0.0.1:11435" OLLAMA_MODELS="$DATI/ollama/models"
trap '[ $? = 0 ] || echo "Installazione non riuscita: controlla la connessione e riprova."' EXIT

echo "Installa il modello AI per conversare in chat."
echo "  Programma: Ollama (gratuito, circa 200 MB)"
echo "  Modello:   qwen3.5:4b (circa 3-4 GB)"
echo "Chiudi FG DJ STUDIO, poi premi Invio per continuare."
read -r
mkdir -p "$DATI/ollama"
cd "$DATI/ollama"

if [ ! -x ollama ]; then
    curl -fL -o ollama.tgz "https://github.com/ollama/ollama/releases/download/$VERSIONE/ollama-darwin.tgz"
    tar -xzf ollama.tgz
    rm ollama.tgz
    [ -x ollama ]
fi

./ollama serve >/dev/null 2>&1 &
SERVER=$!
sleep 5
ESITO=0
./ollama pull qwen3.5:4b || ESITO=1
kill $SERVER
[ $ESITO = 0 ]
echo "FATTO! Apri FG DJ STUDIO: in chat vedrai «Modello AI attivo»."
