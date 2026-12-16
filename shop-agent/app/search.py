import math
from collections import Counter

from .needs import label
from .needs import words as tokens


def ranked(items, words):
    weighted = []
    fields = []
    freq = Counter()
    for p in items:
        name = label(p)
        tags = tokens(p["tags"])
        extra = tokens(p["description_ar"] + " " + p["description_en"])
        fields.append((p, name, tags, extra))
        freq.update(name | tags | extra)
    for p, name, tags, extra in fields:
        score = sum(
            (5 if w in name else 3 if w in tags else 1)
            * math.log(1 + len(items) / freq[w])
            for w in words & (name | tags | extra)
        )
        if score:
            weighted.append((score, p))
    weighted.sort(key=lambda x: (-x[0], x[1]["stock"] == 0, x[1]["price"]))
    return [p for _, p in weighted]
