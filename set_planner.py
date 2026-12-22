"""
Scaletta: mette in fila i brani cercando i passaggi migliori fra vicini e,
se richiesto, un'energia che cresce o che cala.
"""

# Oltre questo numero di brani la ricerca diventerebbe lenta.
MAX_TRACKS = 40


def _target(shape, position, count):
    """Energia ideale (0..1) in quel punto della scaletta."""
    share = position / max(1, count - 1)
    return share if shape == "up" else 1.0 - share


def build_setlist(items, link, energy, start=None, shape=None, count=None):
    """
    items: id dei brani. link(a, b): qualità del passaggio. energy(a): 0..1.
    start: brano che sta suonando (non fa parte del risultato).
    Restituisce gli id in ordine.
    """
    items = list(dict.fromkeys(items))

    if len(items) < 2:
        return items

    size = min(len(items), count or len(items))
    links = {
        (a, b): link(a, b) for a in items for b in items if a != b
    }
    level = {item: energy(item) for item in items}

    if start is not None:
        links.update({(start, b): link(start, b) for b in items})

    def value(path):
        chain = ([start] if start is not None else []) + path
        total = sum(links[pair] for pair in zip(chain, chain[1:]))

        if shape:
            total -= 1.2 * sum(
                abs(level[item] - _target(shape, index, len(path)))
                for index, item in enumerate(path)
            )
        else:
            # Senza un andamento preciso basta evitare gli sbalzi.
            total -= 0.25 * sum(
                abs(level[a] - level[b]) for a, b in zip(path, path[1:])
            )
        return total

    def greedy(first):
        path, left = [first], [i for i in items if i != first]

        while len(path) < size:
            spot = len(path)
            best = max(left, key=lambda i: links[(path[-1], i)] - (
                abs(level[i] - _target(shape, spot, size)) if shape
                else 0.25 * abs(level[i] - level[path[-1]])
            ))
            path.append(best)
            left.remove(best)
        return path

    def improve(path):
        best, score = path, value(path)

        for _ in range(12):
            before = score

            for candidate in _neighbours(best, items):
                new = value(candidate)
                if new > score + 1e-9:
                    best, score = candidate, new
            if score <= before + 1e-9:
                break
        return score, best

    starts = sorted(
        (greedy(first) for first in items), key=value, reverse=True
    )[:3]
    return max((improve(path) for path in starts), key=lambda r: r[0])[1]


def _neighbours(path, items):
    """Scalette quasi uguali: tratti spostati, rovesciati o sostituiti."""
    size = len(path)

    for width in (1, 2, 3):
        for first in range(size - width + 1):
            piece = path[first:first + width]
            rest = path[:first] + path[first + width:]
            for place in range(len(rest) + 1):
                if place != first:
                    yield rest[:place] + piece + rest[place:]

    for first in range(size - 1):
        for last in range(first + 2, size + 1):
            yield path[:first] + path[first:last][::-1] + path[last:]

    if size < len(items):
        for extra in [item for item in items if item not in path]:
            for place in range(size):
                yield path[:place] + [extra] + path[place + 1:]
