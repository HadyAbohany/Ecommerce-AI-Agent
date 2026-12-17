"""Hybrid policy retrieval. Only approved text is shown to shoppers."""

import re
from collections import Counter
from functools import lru_cache
from math import log, sqrt

import httpx

MAP = str.maketrans("أإآىةؤئچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "ااايهويج01234567890123456789")


def norm(text):
    text = re.sub(r"(?<=\d)[,٬](?=\d{3})", "", text)
    return " ".join(
        re.findall(
            r"[a-z0-9\u0621-\u064a]+", re.sub(r"[ـً-ْ]", "", text.lower().translate(MAP))
        )
    )


def terms(text):
    out = set(norm(text).split())
    if "سمعات" in out:
        out.add("سماعات")
    for word in list(out):
        for prefix in ("وبال", "ولل", "وال", "بال", "لل", "ال"):
            if word.startswith(prefix) and len(word) >= len(prefix) + 3:
                out.add(word[len(prefix) :])
        if word.startswith("و") and len(word) > 4:
            out.add(word[1:])
        if word.endswith(("ها", "هم")) and len(word) > 5:
            out.add(word[:-2])
    return out - {
        "و",
        "او",
        "عن",
        "من",
        "في",
        "علي",
        "انا",
        "عايز",
        "ممكن",
        "لو",
        "ليه",
        "هو",
        "هي",
        "فيه",
        "ايه",
        "عندي",
        "عندكم",
        "ده",
        "دي",
        "بكام",
        "كام",
        "لي",
        "اي",
        "اعرف",
        "بتاع",
        "a",
        "is",
        "on",
        "do",
        "what",
        "the",
        "of",
        "to",
        "how",
        "i",
        "you",
        "please",
        "your",
        "can",
        "my",
        "it",
        "for",
        "and",
        "me",
        "want",
        "have",
        "in",
        "are",
    }


def redact(text):
    return re.sub(r"[\w.+-]+@[\w.-]+|\+?[\d ()-]{8,}", "[private]", text)


@lru_cache(maxsize=12)
def lexical(records):
    """Index short paired Arabic/English sections, preserving policy boundaries."""
    fields = []
    freq = Counter()
    for title, tags, ar, en in records:
        keywords = terms(title + " " + tags)
        doc = Counter(norm(f"{title} {tags} {ar} {en}").split())
        doc.update({word: 4 for word in keywords})
        freq.update(doc.keys())
        fields.append((doc, keywords))
    average = sum(doc.total() for doc, _ in fields) / max(1, len(fields))
    return fields, freq, average


def embed(key, texts, task):
    model = "models/gemini-embedding-001"
    payload = [
        {
            "model": model,
            "taskType": task,
            "content": {"parts": [{"text": t}]},
            "outputDimensionality": 768,
        }
        for t in texts
    ]
    r = httpx.post(
        "https://generativelanguage.googleapis.com/v1beta/"
        + model
        + ":batchEmbedContents",
        headers={"x-goog-api-key": key},
        json={"requests": payload},
        timeout=7,
    )
    r.raise_for_status()
    vectors = []
    for emb in r.json()["embeddings"]:
        v = emb["values"]
        length = sqrt(sum(x * x for x in v))
        if not length:
            raise ValueError("empty embedding")
        vectors.append(tuple(x / length for x in v))
    if len(vectors) != len(texts):
        raise ValueError("incomplete batch")
    return vectors


@lru_cache(maxsize=12)
def vectors(key, records):
    return embed(key, records, "RETRIEVAL_DOCUMENT")


def semantic(cfg, text, docs):
    if not cfg.embeddings or not cfg.gemini or not docs:
        return []
    fields = tuple(" ".join(d[k] for k in ("title", "tags", "ar", "en")) for d in docs)
    try:
        query = embed(cfg.gemini, [redact(text)], "RETRIEVAL_QUERY")[0]
        scores = []
        for i in range(0, len(fields), 50):
            for v in vectors(cfg.gemini, fields[i : i + 50]):
                scores.append(sum(x * y for x, y in zip(query, v, strict=True)))
        return scores
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
        return []


def policy(docs, words, plan, similarity):
    records = tuple(tuple(d[k] for k in ("title", "tags", "ar", "en")) for d in docs)
    fields, freq, avg = lexical(records)
    hits = []
    for i, (doc, tags) in enumerate(fields):
        overlap = words & doc.keys()
        exact = words & tags
        bm25 = sum(
            log(1 + (len(docs) - freq[w] + 0.5) / (freq[w] + 0.5))
            * doc[w]
            * 2.2
            / (doc[w] + 1.2 * (0.25 + 0.75 * doc.total() / max(1, avg)))
            for w in overlap
        )
        cosine = similarity[i] if i < len(similarity) else 0
        suggested = plan.intent == "policy" and plan.topic == i
        if (
            exact
            or (len(overlap) >= 2 and (suggested or bm25 >= 2.5))
            or (cosine >= 0.72 and (overlap or suggested or cosine >= 0.82))
        ):
            hits.append((bm25 + 3 * bool(exact) + 5 * cosine + 2 * suggested, i))
    return docs[max(hits)[1]] if hits else None
