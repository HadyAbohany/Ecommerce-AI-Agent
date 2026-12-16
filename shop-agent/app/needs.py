"""Catalog-derived preferences. Save store terms and decision state, never raw turns."""

import re
from collections import Counter
from functools import lru_cache

from .retrieval import norm, terms

# Use-case synonyms help with colloquial questions. Merchants can add their own
# categories and use cases in catalog tags without changing this module.
ALIASES = {
    "مواصلات مترو طياره طيران سفر commuting commute flight travel": "سفر travel",
    "محاضرات مذاكره دراسه study studying": "مذاكره دراسه study",
    "زووم اجتماعات ميتنجز مكالمات مكالمه مكالماتي شغل meetings call calls zoom": "مكالمات calls",
    "تمارين جري جيم رياضه تمرين running workouts sports gym exercise workout": "تمرين جيم gym workout",
    "دوشه ضوضاء عزل noise cancellation anc": "عزل cancellation",
    "مايك مايكروفون ميكروفون mic microphone": "ميكروفون microphone",
}
USES = [(terms(k), terms(v)) for k, v in ALIASES.items()]
USE_WORDS = set().union(*(keys | values for keys, values in USES))

YES = set(
    map(
        norm,
        (
            "آه",
            "اه طبعا",
            "أيوه",
            "ايوة ضيفها",
            "تمام",
            "تمام كده",
            "تم",
            "موافق",
            "موافقة",
            "ماشي",
            "اشطا",
            "يلا",
            "اتفقنا",
            "خلاص هاخدها",
            "هاخدها",
            "هاخده",
            "يلا بينا",
            "نعم",
            "اوكي",
            "اوكى",
            "yes",
            "yes please",
            "sure",
            "go ahead",
            "ok",
            "okay",
            "i'll take it",
            "sounds good",
        ),
    )
)
NO = set(
    map(
        norm,
        (
            "لا",
            "لا شكرا",
            "لأ",
            "مش عايز",
            "كفاية",
            "متابعش",
            "وقف",
            "شكرا",
            "تسلم",
            "خلاص شكرا",
            "بلاش",
            "no",
            "no thanks",
            "stop",
            "thanks",
            "never mind",
        ),
    )
)


def paused(t):
    return t in NO or any(
        s in t
        for s in (
            "هفكر",
            "هفكر فيها",
            "هفكر وارجع",
            "افكر شويه",
            "مش دلوقتي",
            "بعدين بقي",
            "مش هشتري",
            "مش مهتم",
            "مش عايز اشتري",
            "متبعتش",
            "سيبني افكر",
            "not now",
            "think about it",
            "maybe later",
            "not interested",
            "stop asking",
            "don't want to buy",
        )
    )


def objection(t):
    words = terms(t)
    if words & terms("منافس المنافس برا بره elsewhere competitor") or any(
        x in t
        for x in (
            "لقيتها",
            "لقيته",
            "مكان تاني",
            "محل تاني",
            "عند غيركم",
            "ناس تانيه",
            "another shop",
            "another store",
            "found it",
        )
    ):
        return "competitor"
    if (
        words & terms("خصم تخفيض فصال فاصل تنزل تخفض discount coupon deal promo")
        or "اخرها كام" in t
        or "اخر سعر" in t
        or "best price" in t
        or "final price" in t
        or "ينفع تقلل" in t
    ):
        return "discount"
    if words & terms(
        "غالي غاليه غاليين غاليه اغلي مكلف مكلفه اوفر ارخص cheaper expensive pricey overpriced"
    ) or any(
        x in t
        for x in ("فوق ميزانيتي", "كتير عليا", "السعر عالي", "too much", "over budget")
    ):
        return "price"
    if (
        words & terms("بكره بكرا النهارده مستعجل الحق tomorrow urgent today")
        or "قبل يوم" in t
    ):
        return "deadline"
    if (
        words
        & terms(
            "خايف قلقان خايفه جوده عيب بايظ بايظه اصلي اصليه مضمون مضمونه ثقه broken trust quality original genuine worried reliable"
        )
        or "مش واثق" in t
    ):
        return "trust"
    if words & terms("محتار متردد متردده confused unsure") or any(
        x in t for x in ("مش مقتنع", "مش متاكد", "مستاهله", "worth it", "not sure")
    ):
        return "hesitation"
    return ""


def budget(t):
    for phrase, amount in [
        ("الف وخمسميه", "1500"),
        ("الف وخمسمائه", "1500"),
        ("الف وخمسمايه", "1500"),
        ("الف ونص", "1500"),
        ("الفين ونص", "2500"),
        ("الفين", "2000"),
        ("الف", "1000"),
    ]:
        t = re.sub(r"\b" + phrase + r"\b", amount, t)
    t = re.sub(r"\b([1-9]) (?:الاف|تلاف)\b", r"\g<1>000", t)
    span = re.search(r"(?:بين|من|from|between) +(\d+) +(?:و|لحد|الي|to|and) *(\d+)", t)
    if span and 0 < int(span[1]) < int(span[2]) <= 10_000_000:
        return int(span[2])
    m = re.search(
        r"(?:^|\s)(?:ميزانيتي|ميزانيه|حدودي|معايا|اخري|حدي|لحد|حدود|تحت|اقصي حد|اقل من|مايزيدش عن|up to|budget(?: of| is)?|under|below|at most|max|within)\s*(?:هي |حوالي |في حدود |ب)?(\d{1,8})\b",
        t,
    )
    if not m and objection(t) != "competitor":
        m = re.search(r"(?:^|\s)ب?(\d{3,8})(?=\s*(?:$|جنيه|ج|egp|بالشحن|شامل))", t)
    return int(m[1]) if m and 0 < int(m[1]) <= 10_000_000 else None


@lru_cache(maxsize=14000)
def words(value):
    return frozenset(terms(value))


def label(p):
    return words(p["ar"] + " " + p["en"] + " " + p["sku"])


def tags(p):
    return label(p) | words(p["tags"])


def features(p):
    return tags(p) | words(p["description_ar"] + " " + p["description_en"])


def named(items, t):
    hay = " " + t + " "
    matched = []
    for p in items:
        names = [norm(p[k]) for k in ("sku", "ar", "en")]
        pos = [
            hay.index(prefix + x + " ")
            for x in names
            for prefix in (" ", " و")
            if x and prefix + x + " " in hay
        ]
        if pos:
            matched.append((min(pos), p))
    return [p for _, p in sorted(matched, key=lambda pair: pair[0])]


def near(p, base):
    # Avoid cross-selling unrelated products just because they share a use case.
    if p["sku"] == base["sku"]:
        return True
    if base.get("subcategory"):
        return (p.get("category"), p.get("subcategory")) == (
            base["category"],
            base["subcategory"],
        )
    common = (
        (tags(p) & tags(base))
        - USE_WORDS
        - terms("بلوتوث لاسلكي لاسلكيه bluetooth wireless smart سمارت")
    )
    return bool(common & (label(p) | label(base))) or len(common) >= 2


def signals(t, items, ctx, explicit):
    tokens = terms(t)
    vocabulary = set().union(*(tags(p) for p in items))
    freq = Counter(k for p in items for k in label(p))
    found = {w for w in vocabulary & tokens if not w.isnumeric()}
    # Features in the prose can also be hard requirements.
    uses = set()
    for aliases, synonyms in USES:
        if tokens & aliases:
            uses.update(synonyms)
    found |= uses
    old = set(ctx.get("focus", []))
    category = {
        w
        for w in found
        if w not in USE_WORDS and (freq[w] > 1 or sum(w in tags(p) for p in items) > 1)
    }
    prior = set(ctx.get("category", []))
    if (
        (explicit or category)
        and prior
        and not any(
            prior & tags(p) and (p in explicit if explicit else category & tags(p))
            for p in items
        )
    ):
        old = set()
        prior = set()
        for k in ("required", "exclude", "rejected", "uses", "unverified"):
            ctx.pop(k, None)
    prior = category or prior
    if uses:
        old -= USE_WORDS
        ctx["uses"] = sorted(uses)
    if explicit:
        old = set()
        if not uses and not any(p["sku"] in ctx.get("last", []) for p in explicit):
            ctx.pop("uses", None)
    hard = re.search(
        r"(?:لازم|ضروري|بشرط|اهم حاجه|مهم عندي|must have|must be|need to have|only)\s+(.+)",
        t,
    )
    if any(
        x in t
        for x in (
            "مش لازم",
            "مش مهم",
            "من غير الشرط",
            "مش ضروري",
            "no longer need",
            "optional",
        )
    ):
        ctx.pop("required", None)
        ctx.pop("unverified", None)
        ctx.pop("uses", None)
        uses = set()
        old -= USE_WORDS
        found -= USE_WORDS
    elif hard:
        must = terms(hard[1].split(" بس ")[0]) & set().union(
            *(features(p) for p in items)
        )
        must -= prior | terms("فيها فيه يكون تكون مع عندي it with have has")
        required = set(ctx.get("required", [])) | must
        if not required and uses:
            required = uses & vocabulary
        ctx["unverified"] = not (required or prior & terms(hard[1]))
        ctx["required"] = sorted(required)[:8]
    excluded = re.search(r"(?:مش عايز|مش عاوز|بلاش|من غير|without|exclude)\s+(\S+)", t)
    if excluded:
        bad = terms(excluded[1]) & vocabulary
        ctx["exclude"] = sorted(bad)[:8]
        found -= bad
        old -= bad
        prior -= bad
    elif found & set(ctx.get("exclude", [])):
        ctx.pop("exclude", None)
    if not hard and found and not ctx.get("required"):
        ctx.pop("unverified", None)
    if found or prior or old:
        ctx.update(category=sorted(prior)[:8], focus=sorted(prior | found | old)[:20])
    return found


def use_reason(p, priorities, lang):
    choices = [
        ("سفر travel", "للمواصلات والسفر", "for travel"),
        ("مكالمات calls", "للمكالمات", "for calls"),
        ("جيم تمرين gym workout", "للتمرين", "for workouts"),
        ("دراسه مذاكره study", "للمذاكرة", "for studying"),
        ("عزل cancellation", "لعزل الضوضاء", "for noise cancellation"),
        (
            "ميكروفون microphone",
            "لو الميكروفون مهم ليك",
            "if a microphone matters to you",
        ),
    ]
    for keys, ar, en in choices:
        if priorities & terms(keys) & features(p):
            return ar if lang == "ar" else en
    return ""


def priorities_for(picks, lang):
    options = []
    for _, synonyms in USES:
        matches = [p for p in picks if features(p) & synonyms]
        if matches and len(matches) < len(picks):
            answer = use_reason(matches[0], synonyms, lang)
            if answer:
                options.append(answer)
    return options[:3]


def resolve_uses(pool, priorities):
    groups = [synonyms for _, synonyms in USES if priorities & synonyms]
    full = [p for p in pool if all(synonyms & features(p) for synonyms in groups)]
    if full:
        return full, False
    partial = [p for p in pool if priorities & features(p)]
    return partial, len(groups) > 1
