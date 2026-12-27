"""
Memoria del DJ: voti alle transizioni, passaggi preferiti, gusti, cose da
ricordare e ordini da eseguire più avanti. Sta in memoria.json e resta
anche dopo la chiusura dell'app.
"""

import json
import os
import time

from pathlib import Path

from percorsi import DATA_DIR


MEMORY_FILE = DATA_DIR / "memoria.json"
MAX_VOTES = 2000
MAX_HISTORY = 200
EMPTY = {
    "votes": [], "kept": {}, "taste": {}, "notes": [], "orders": [],
    "history": []
}


class DJMemory:

    def __init__(self, path=None):
        self.path = Path(path or MEMORY_FILE)
        self.data = {key: type(value)() for key, value in EMPTY.items()}
        self._load()

    def _load(self):
        if not self.path.is_file():
            return

        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))

            for key, value in EMPTY.items():
                if isinstance(stored.get(key), type(value)):
                    self.data[key] = stored[key]
        except (OSError, ValueError, AttributeError):
            # Illeggibile: si mette da parte e si ricomincia.
            try:
                os.replace(self.path, self.path.with_suffix(".rovinata"))
            except OSError:
                pass

        # Gli orari già passati non servono più.
        self.data["orders"] = [
            order for order in self.data["orders"]
            if order["when"].get("at", time.time()) >= time.time() - 60
            # Un mashup che si stava preparando finisce con la serata.
            and not order.get("hidden")
        ]

    def save(self):
        temporary = self.path.with_suffix(".tmp")

        try:
            temporary.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=1),
                encoding="utf-8"
            )
            os.replace(temporary, self.path)
        except OSError:
            # Disco pieno o cartella protetta: la memoria vale fino alla
            # chiusura, ma la musica non si ferma.
            pass

    @property
    def orders(self):
        return self.data["orders"]

    @property
    def notes(self):
        return self.data["notes"]

    @property
    def history(self):
        return self.data["history"]

    # --------------------------------------------------
    # VOTI
    # --------------------------------------------------

    @staticmethod
    def _pair(first, second):
        return f"{first}>{second}"

    @staticmethod
    def _same(vote, plan):
        return (vote["from"], vote["to"], vote["style"]) == (
            plan["from_id"], plan["track_id"], plan["style"]
        )

    def vote_of(self, plan):
        """+1, -1 o 0 se questo passaggio non è stato votato."""
        return next(
            (v["vote"] for v in self.data["votes"] if self._same(v, plan)), 0
        )

    def vote(self, plan, value, note=""):
        """Un voto per ogni coppia di brani e tecnica; 0 lo toglie."""
        votes = [v for v in self.data["votes"] if not self._same(v, plan)]

        if value:
            votes.append({
                "from": plan["from_id"], "to": plan["track_id"],
                "style": plan["style"], "vote": value,
                "bars": plan["bars"], "smooth": plan["smooth"],
                "start": round(plan["start_time"], 2),
                "entry": round(plan["entry_time"], 2),
                "note": note, "when": int(time.time())
            })

        self.data["votes"] = votes[-MAX_VOTES:]
        self.save()

    def add_mix(self, plan, titles):
        """Aggiunge una transizione allo storico, con ciò che serve al voto."""
        mix = {key: plan[key] for key in (
            "from_id", "track_id", "style", "bars", "smooth"
        )}
        mix.update(
            start_time=round(float(plan["start_time"]), 2),
            entry_time=round(float(plan["entry_time"]), 2),
            titles=titles, when=int(time.time())
        )
        self.history.append(mix)
        del self.history[:-MAX_HISTORY]
        self.save()
        return mix

    def style_bias(self, first, second):
        """Quanto favorire ogni tecnica tra questi due brani."""
        counts, bias = {}, {}

        for vote in self.data["votes"]:
            up, down = counts.get(vote["style"], (0, 0))
            counts[vote["style"]] = (
                up + (vote["vote"] > 0), down + (vote["vote"] < 0)
            )

        for style, (up, down) in counts.items():
            # Con pochi voti conta poco.
            bias[style] = 0.5 * (up - down) / (up + down + 2)

        for vote in self.data["votes"]:
            if (vote["from"], vote["to"]) == (first, second):
                bias[vote["style"]] += 0.8 if vote["vote"] > 0 else -1.2

        return bias

    def pair_bias(self, first, second):
        """Quanto favorire il secondo brano dopo il primo."""
        total = sum(
            v["vote"] for v in self.data["votes"]
            if (v["from"], v["to"]) == (first, second)
        ) + (2 if self._pair(first, second) in self.data["kept"] else 0)
        return max(-0.15, min(0.15, 0.06 * total))

    # --------------------------------------------------
    # PASSAGGI SCELTI IN ANTEPRIMA
    # --------------------------------------------------

    def keep(self, plan):
        self.data["kept"][self._pair(plan["from_id"], plan["track_id"])] = {
            "style": plan["style"],
            "ending": plan.get("ending"),
            "options": {
                "smooth": plan["smooth"], "bars": plan["bars"],
                "extras": list(plan["extras"]), "order": plan["order"],
                "blend": plan["blend"], "length": 1.0, "styles": None
            }
        }
        self.save()

    def kept(self, first, second):
        return self.data["kept"].get(self._pair(first, second))

    # --------------------------------------------------
    # GUSTI, APPUNTI, ORDINI
    # --------------------------------------------------

    def set_taste(self, track_ids, value):
        """+1 piace, -1 da non scegliere da solo, 0 indifferente."""
        for track_id in track_ids:
            self.data["taste"].pop(track_id, None)
            if value:
                self.data["taste"][track_id] = value
        self.save()

    def taste(self, track_id):
        return self.data["taste"].get(track_id, 0)

    def add_note(self, text):
        if text not in self.notes:
            self.notes.append(text)
            del self.notes[:-60]
            self.save()

    def add_order(self, when, then, repeat=False, hidden=False):
        order = {
            "when": when, "then": then, "repeat": repeat, "hidden": hidden
        }
        self.orders.append(order)
        self.save()
        return order

    def remove(self, kind, item):
        """Toglie un elemento: kind è una delle voci di EMPTY."""
        content = self.data[kind]

        if isinstance(content, dict):
            content.pop(item, None)
        elif item in content:
            content.remove(item)
        self.save()
