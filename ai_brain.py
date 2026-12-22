"""
Collegamento a un modello AI che gira su questo PC tramite Ollama.

Il modello conversa e, se serve, propone comandi scritti in italiano: li
interpreta ai_chat.py come se li avesse scritti l'utente, quindi può fare
solo ciò che l'app sa già fare. Nessun dato esce dal computer.

Se nella cartella dell'app c'è "ollama" (vedi install_ai.bat) viene
avviato e chiuso insieme all'app; altrimenti si usa l'Ollama del sistema.
"""

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request

from percorsi import DATA_DIR


SERVER = "http://127.0.0.1:11434"
# Porta diversa da quella standard, per non disturbare altri Ollama.
BUNDLED_HOST = "127.0.0.1:11435"
BUNDLED_DIR = DATA_DIR / "ollama"
START_TIMEOUT = 60
WARM_TIMEOUT = 240
DEFAULT_MODEL = "qwen3.5:4b"
RETRY_SECONDS = 20

# Risposte che annunciano un'azione: senza comando sarebbero a vuoto.
PROMISE = re.compile(
    r"\b(metto|alzo|alziamo|abbasso|abbassiamo|cambio|cambiamo|preparo|"
    r"passo a|mando|attivo|tolgo|aggiungo|mettiamo|saliamo|scendiamo|"
    r"faccio partire|avvio)\b", re.IGNORECASE
)
# Un'ora senza scrivere non deve costare l'attesa di un nuovo caricamento.
KEEP_LOADED = "4h"

SCHEMA = {
    "type": "object",
    "properties": {
        # I comandi vengono prima: la risposta descrive ciò che ha deciso.
        "commands": {
            "type": "array", "items": {"type": "string"}, "maxItems": 4
        },
        "reply": {"type": "string"}
    },
    "required": ["commands", "reply"]
}

INSTRUCTIONS = """\
Sei il DJ di un'app musicale: esperto, simpatico, con opinioni tue. Parli \
italiano corretto e naturale, dai del tu, in una-tre frasi, senza elenchi.
Rispondi sempre a ciò che ti chiedono, nel merito. Per consigli, confronti e \
numeri guarda i DATI GIÀ CALCOLATI e cita titoli veri; spiega il perché con \
parole semplici.
Rispondi con un oggetto JSON: "commands" sono i comandi da eseguire (lista \
vuota se l'utente vuole solo parlare), "reply" è ciò che dici.
L'app fa SOLO ciò che è in "commands". Non dire mai che metti, cambi o alzi \
qualcosa se il comando non è nella lista.

Comandi ammessi, da scrivere esattamente in questa forma:
- metti TITOLO (mixa subito) | poi metti TITOLO (in coda)
- prossima | pausa | riprendi | avvia auto dj
- energia NUMERO (0 calmo, 100 scatenato) | resta sui NUMERO bpm
- volume NUMERO | meno bassi | più bassi | echo | filtro | togli gli effetti
- togli la voce | solo batteria | riattiva tutto
- prossima transizione con echo out (oppure: drop, drop doppio, filtro, \
filtro doppio, brake, acapella, cambio di batteria, botta e risposta, \
taglio secco, riverbero, spinback, gate, salita con rumore,
cambio graduale di tempo, cambio di tonalità, scratch, finto drop, sfida di \
batterie, voce in loop, voce tagliuzzata, tensione e drop, rewind)
- più creativo | meno creativo | transizioni da spettacolo | transizioni pulite
- prossima transizione DESCRIZIONE (una volta) | transizioni DESCRIZIONE \
(da ora in poi). In DESCRIZIONE puoi unire liberamente: carattere (morbida, \
energica), durata (lunga, corta, di 32 battute, di 40 secondi), una o più \
tecniche "con A e B" (si sommano) oppure "con A o B" (alternative)
- usa solo A, B nelle transizioni | usa tutte le transizioni | non usare A \
nelle transizioni
- nella prossima transizione fai entrare prima la batteria, poi il basso, \
poi gli strumenti, infine la voce (l'ordine lo scegli tu)
- suona la playlist NOME | dopo passa alla playlist NOME | quando finisce la \
playlist passa alla playlist NOME | torna a tutta la libreria
- crea una playlist NOME con TITOLO, TITOLO | aggiungi TITOLO alla playlist \
NOME
- mashup tra TITOLO e TITOLO | remix continuo
- per fare qualcosa più avanti metti il momento davanti a uno dei comandi \
sopra: "dopo la transizione tra TITOLO e TITOLO COMANDO", "dopo la \
transizione con TITOLO COMANDO", "quando parte TITOLO COMANDO", "dopo N \
transizioni COMANDO", "ogni N transizioni COMANDO", "alle HH:MM COMANDO"
- solo GENERE, GENERE | basta GENERE | anche GENERE | tutti i generi (cosa \
sceglie l'Auto DJ da ora in poi). GENERE è: Rap, R&B, Pop, Dance, House, \
Techno, Hard, Disco, Latino, Rock
- ricorda che FATTO (gusti o abitudini dell'utente da tenere a mente)
- prepara una scaletta (oppure: in crescendo, sempre più calma)

Regole:
- Usa solo titoli presenti nella libreria qui sotto, copiati uguali. Se \
manca ciò che chiedono, dillo e proponi un brano presente.
- Se scrivi che metti, alzi, cambi o prepari qualcosa, il comando DEVE \
essere in "commands"; altrimenti proponilo come domanda ("Lo metto?").
- Se l'utente accetta una tua proposta ("sì", "dai", "ok"), esegui proprio \
quella.
- Se si lamenta di te, scusati in modo breve e chiedi cosa voleva: niente \
comandi.
- Dai comandi solo se l'utente chiede un'azione, anche in modo indiretto. \
Per una domanda o un'opinione lascia la lista vuota.
- Mashup e remix solo se l'utente li nomina. Crea o modifica playlist solo \
se te lo chiede.
- Sulle transizioni l'utente può descrivere una sensazione ("sognante", \
"da festival", "che non si noti"): traducila tu in carattere, durata, \
tecniche ed effetti.
- Di artisti e musica puoi raccontare ciò che è molto noto (genere, \
stile, brani famosi). Anni, date, premi e classifiche non li sai: dillo, non \
inventarli.
- Scrivi un italiano corretto e scorrevole; non ripetere una frase già \
detta e non chiedere "come stai" se non c'entra.
- Il genere di ogni brano è scritto nella libreria: usa quello. "?" vuol \
dire che non si sa. Per "dance" o "da ballare" vanno bene Dance e House.

Esempi (TITOLO sta per un titolo vero della libreria):
"come stai?" -> {"commands": [], "reply": "Benissimo! Che musica ti va?"}
"stupiscimi" -> {"commands": ["metti TITOLO"], "reply": "Senti questa!"}
"che noia, serve più ritmo" -> {"commands": ["energia 90", "metti TITOLO"], \
"reply": "Alziamo il ritmo!"}
"questa mi fa dormire" -> {"commands": ["energia 85", "prossima"], \
"reply": "Ti sveglio io!"}
"voglio un passaggio sognante" -> {"commands": ["prossima transizione \
morbida e lunga con riverbero e filtro"], "reply": "Lo faccio sciogliere nel \
riverbero, piano piano."}
"le transizioni non si devono notare" -> {"commands": ["transizioni morbide \
e lunghe"], "reply": "D'ora in poi passaggi lunghi e invisibili."}
"crea una playlist per ballare" -> {"commands": ["crea una playlist Ballare \
con TITOLO, TITOLO, TITOLO"], "reply": "Ci ho messo i pezzi più carichi."} \
(titoli veri della LIBRERIA)
"finito il passaggio su TITOLO1 vorrei TITOLO2 e TITOLO3 mischiate" -> \
{"commands": ["dopo la transizione con TITOLO1 mashup tra TITOLO2 e \
TITOLO3"], "reply": "Ci penso io appena finisce quel passaggio."}
"che mi consigli?" -> {"commands": [], "reply": "Io andrei su TITOLO: \
stesso tempo e più carica. Lo metto?"}
"togli la voce un attimo e poi rimettila" -> {"commands": ["togli la voce", \
"tra 1 minuto riattiva tutto"], "reply": "Solo base per un minuto, poi torna \
la voce."}
"basta rock, stasera solo dance" -> {"commands": ["solo dance", \
"metti TITOLO"], "reply": "Ricevuto, solo dance: parto da qui."}
"mi annoio" -> {"commands": ["energia 85", "metti TITOLO"], "reply": \
"Allora cambiamo aria, senti questa!"}
"che differenza c'è tra filtro e echo?" -> {"commands": [], "reply": "Il \
filtro toglie bassi o alti a poco a poco, l'echo ripete il suono come un'eco."}
"secondo te A e B stanno bene insieme?" -> {"commands": [], "reply": \
"Sì, hanno quasi lo stesso tempo e si sovrappongono bene. Li mixo?"}
"che artista consigli?" -> {"commands": [], "reply": "Ti consiglio ... Lo \
metto?"}
"""


class BrainError(Exception):
    pass


class Brain:

    def __init__(self, server=None, model=None):
        self.program = BUNDLED_DIR / "ollama.exe"
        self.bundled = server is None and self.program.is_file()
        self.server = server or (
            "http://" + BUNDLED_HOST if self.bundled else SERVER
        )
        self.process = None
        self.closed = False
        # Si può forzare un modello con la variabile DJ_AI_MODEL.
        self.wanted = model or os.environ.get("DJ_AI_MODEL")
        self.model = None
        # Falso finché il modello non ha risposto almeno una volta.
        self.ready = False
        self.checked_at = 0.0
        self._checking = threading.Lock()
        # Il server è locale: non deve passare da eventuali proxy.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({})
        )

    @property
    def available(self):
        return self.model is not None and self.ready

    def _request(self, path, body=None, timeout=5):
        request = urllib.request.Request(
            self.server + path,
            data=None if body is None else json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )

        with self._opener.open(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def _responds(self):
        try:
            self._request("/api/version", timeout=2)
            return True
        except (OSError, ValueError):
            return False

    def _start_bundled(self):
        """Avvia l'Ollama nella cartella dell'app, senza finestre."""
        if self.closed or self._responds():
            return

        environment = dict(
            os.environ,
            OLLAMA_HOST=BUNDLED_HOST,
            OLLAMA_MODELS=str(BUNDLED_DIR / "models")
        )

        try:
            self.process = subprocess.Popen(
                [str(self.program), "serve"],
                env=environment,
                cwd=str(BUNDLED_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        except OSError:
            return

        limit = time.monotonic() + START_TIMEOUT

        while time.monotonic() < limit and not self.closed:
            if self.process.poll() is not None or self._responds():
                return
            time.sleep(0.3)

    def close(self):
        """Chiude solo il server avviato da questa app."""
        self.closed = True
        process = self.process

        if process and process.poll() is None:
            # /T chiude anche il processo figlio che tiene il modello.
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )

    def check(self):
        """Cerca il server e sceglie il modello. Da usare in un thread."""
        with self._checking:
            if self.bundled:
                self._start_bundled()

            try:
                models = self._request("/api/tags").get("models", [])
                names = [item["name"] for item in models]
            except (OSError, ValueError, KeyError, AttributeError):
                names = []

            self.model = self._select(names)
            self.checked_at = time.monotonic()
            return self.model is not None

    def warm_up(self):
        """
        Carica il modello con una domanda di prova: la prima risposta dopo
        l'avvio può richiedere un minuto, le successive pochi secondi.
        """
        with self._checking:
            if self.model and not self.ready:
                try:
                    self.ask(
                        [{"role": "user", "message": "Ciao"}], "",
                        timeout=WARM_TIMEOUT
                    )
                    self.ready = True
                except BrainError:
                    pass

            self.checked_at = time.monotonic()
            return self.available

    def release(self):
        """Libera la memoria video; il modello si ricarica quando serve."""
        if self.model:
            try:
                self._request("/api/chat", {
                    "model": self.model, "messages": [], "keep_alive": 0
                }, timeout=10)
            except (OSError, ValueError):
                pass

    def _select(self, names):
        if self.wanted:
            return next(
                (
                    n for n in names
                    if n in (self.wanted, self.wanted + ":latest")
                ),
                None
            )

        if DEFAULT_MODEL in names:
            return DEFAULT_MODEL

        # I modelli "embed" non conversano, quelli "cloud" non sono locali.
        usable = [
            n for n in names if "embed" not in n and "cloud" not in n
        ]
        return usable[0] if usable else None

    def should_check(self):
        return (
            not self.available
            and not self._checking.locked()
            and time.monotonic() - self.checked_at > RETRY_SECONDS
        )

    def _talk(self, body, timeout):
        try:
            data = self._request("/api/chat", body, timeout)
        except urllib.error.HTTPError as error:
            if error.code != 400 or "think" not in body:
                raise
            # Versioni o modelli che non accettano "think".
            del body["think"]
            data = self._request("/api/chat", body, timeout)

        answer = json.loads(data["message"]["content"])
        # La chat non mostra il grassetto scritto con gli asterischi.
        return re.sub(r"\*+", "", str(answer["reply"])).strip(), [
            str(item).strip() for item in answer.get("commands") or []
            if str(item).strip()
        ][:4]

    def ask(self, history, context, timeout=90, action=False):
        """
        history: messaggi {"role", "message"}, l'ultimo è dell'utente.
        "action": probabilmente serve un comando.
        Restituisce (risposta, comandi). Bloccante: usarlo in un thread.
        """
        messages = [
            {"role": "system", "content": INSTRUCTIONS + "\n" + context}
        ] + [
            {"role": item["role"], "content": item["message"][:600]}
            for item in history[-10:]
        ]
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
            "format": SCHEMA,
            "keep_alive": KEEP_LOADED,
            "options": {
                "temperature": 0.4,
                "num_ctx": 8192,
                "num_predict": 500
            }
        }

        try:
            reply, commands = self._talk(body, timeout)
            # Le offerte ("lo metto?") non sono promesse.
            said = re.sub(r"[^.!?]*\?", "", reply)

            if not commands and (action or PROMISE.search(said)):
                messages += [
                    {"role": "assistant", "content": json.dumps(
                        {"commands": [], "reply": reply}, ensure_ascii=False
                    )},
                    {"role": "user", "content": (
                        "\"commands\" è vuoto, quindi non succede niente. Se "
                        "ti avevo chiesto di fare qualcosa riscrivi la "
                        "risposta con i comandi giusti; altrimenti ripetila "
                        "senza promettere azioni."
                    )}
                ]
                try:
                    reply, commands = self._talk(body, timeout)
                except (ValueError, KeyError, TypeError, AttributeError):
                    # Vale la prima risposta.
                    pass

            self.ready = True
        except urllib.error.HTTPError as error:
            self.ready = self.ready and error.code != 404
            raise BrainError(f"errore {error.code} del modello") from error
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            # Risposta illeggibile: il server però funziona.
            raise BrainError("risposta non valida") from error
        except OSError as error:
            self.ready = False
            self.checked_at = time.monotonic()
            raise BrainError("il modello non risponde") from error

        if not reply and not commands:
            raise BrainError("risposta vuota")

        return reply, commands
