"""
Il DJ non sta fermo fra una transizione e l'altra: alla fine delle frasi fa
un tocco (stacco, rullata, eco sulla voce...). Decide quando e quale; il
suono lo prepara performance.py e lo esegue il motore audio.
"""

import threading

from performance import TOUCHES
from smart_dj import Grid


# Battute fra un tocco e l'altro, per livello di fantasia.
SPACING = {1: 32, 2: 16}
LEVELS = ("pulite", "creative", "da spettacolo")


class LiveShow:
    """Da unire alla finestra principale."""

    def setup_live_show(self):
        self.last_touch = [None, None]     # (brano, battuta)
        self.recent_touches = []
        self._touching = False

    def update_live_show(self):
        """Dieci volte al secondo: prenota il prossimo tocco."""
        engine, deck = self.engine, self.active_deck
        level = self.smart_dj.options["creative"]
        track = self.deck_tracks[deck]

        if (
            not level or not self.auto_dj or self._touching or engine.touch
            or engine.monitor or not track or not track.get("analysis")
            or not engine._touchable(deck)
        ):
            return

        grid = Grid(track)

        if not grid.stable:
            return

        position = engine.get_position(deck)
        here = grid.position(position)
        # Prima battuta di frase abbastanza lontana da poterla preparare.
        bar = int(here) + 3
        bar += (grid.phrase - bar) % 8

        if bar > here + 5 or bar < 8 or bar + 2 > grid.last:
            return

        last = self.last_touch[deck]

        if last and last[0] == track["id"] and (
            0 <= bar - last[1] < SPACING[level]
        ):
            return

        armed = engine.armed

        if armed and grid.time(bar + 2) > armed["start_time"]:
            # Subito dopo c'è la transizione: niente confusione.
            return

        self.last_touch[deck] = (track["id"], bar)
        kinds = self.touch_order(grid, bar)
        moment = grid.time(bar)
        self._touching = True

        def prepare():
            try:
                for kind in kinds:
                    if engine.prepare_touch(deck, kind, moment):
                        self.recent_touches = (
                            self.recent_touches + [kind]
                        )[-4:]
                        break
            except Exception as error:
                # Un tocco mancato non deve mai fermare la serata.
                engine.events.append(("error", str(error)))
            finally:
                self._touching = False

        if not engine.background:
            prepare()
        else:
            threading.Thread(target=prepare, daemon=True).start()

    def touch_order(self, grid, bar):
        """Tocchi adatti a quel punto, dal più indicato."""
        after = grid.mean(grid.energy, bar, 4)
        before = grid.mean(grid.energy, bar - 4, 4)
        sung = grid.mean(grid.vocals, bar - 2, 2)
        starts = grid.mean(grid.vocals, bar, 1)
        value = {
            "drum_gap": 0.6 + 0.3 * after,
            "roll": 0.5 + (after - before),
            "voice_echo": 0.3 + 0.6 * sung,
            "sweep": 0.45 + 1.2 * max(0.0, after - before),
            "acapella": 0.2 + 0.7 * sung * after,
            "stutter": 0.2 + 0.6 * starts,
            "juggle": 0.35 + 0.35 * after
        }

        for age, kind in enumerate(reversed(self.recent_touches)):
            value[kind] -= 0.8 / (age + 1)

        return sorted(value, key=value.get, reverse=True)

    def touch_text(self):
        """Nome del tocco che si sente adesso."""
        touch = self.engine.touch

        if touch and touch["next"] is not None and touch["next"] >= 0:
            return TOUCHES[touch["kind"]]
        return ""

    # ==================================================
    # COMANDI
    # ==================================================

    def cmd_creative(self, level=None, step=None):
        """Fantasia del DJ: 0 pulite, 1 creative, 2 da spettacolo."""
        before = self.smart_dj.options["creative"]
        wanted = before + step if level is None else level
        level = max(0, min(2, wanted))
        self._set_choice(self.creative_combo, level)
        self.smart_dj.options["creative"] = level

        if not level:
            self.engine.touch = None

        self.replan_mix()

        if wanted > 2:
            return (
                "Sono già al massimo della fantasia: passaggi in più fasi, "
                "voci tagliuzzate, rullate, finti drop e tocchi durante i "
                "brani. Per cambiarla subito scrivi «mixa ora»."
            )
        return (
            "Transizioni pulite: niente campionamenti né tocchi durante i "
            "brani.",
            "Transizioni creative: ogni tanto un passaggio in più fasi, e un "
            "tocco ogni 32 battute.",
            "Modalità spettacolo: voci rimontate, rullate, finti drop, "
            "rewind, e un tocco ogni 16 battute mentre i brani suonano."
        )[level]
