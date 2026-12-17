"""Catalog-derived preferences. Save store terms and decision state, never raw turns."""

import re
from collections import Counter
from functools import lru_cache

from .retrieval import norm, terms

# Use-case synonyms help with colloquial questions. Merchants can add their own
# categories and use cases in catalog tags without changing this module.
ALIASES = {
    "مواصلات مترو طياره طيران سفر commuting commute flight travel": "سفر travel",
    "محاضرات مذاكره مزاكره دراسه study studying": "مذاكره دراسه study",
    "زووم اجتماعات ميتنجز ميتنجات مكلمات مكالمات مكالمه مكالماتي شغل meetings call calls zoom": "مكالمات calls",
    "تمارين تمرينات جري جيم رياضه تمرين running workouts sports gym exercise workout": "تمرين جيم gym workout",
    "دوشه ضوضاء عزل بعزل noise cancellation anc": "عزل cancellation",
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
            "خلاص بلاش",
            "غيرت رأيي",
            "خلاص غيرت رأيي",
            "خلاص مش عايزها",
            "مش عايزها",
            "مش عايزاه",
            "مش عايزه",
            "مش عاوزها",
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
    if (
        (words & terms("امازون جوميا نون amazon jumia noon") and re.search(r"\d", t))
        or words & terms("منافس المنافس برا بره elsewhere competitor")
        or any(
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
        or any(
            phrase in t
            for phrase in (
                "اخر كلام",
                "كام في الاخر",
                "تظبطلي السعر",
                "تظبط السعر",
                "تعمل حسابي",
                "اعمل حسابي في السعر",
                "تنزل في السعر",
            )
        )
    ):
        return "discount"
    if words & terms(
        "غالي غاليه غاليين غاليه اغلي مكلف مكلفه اوفر ارخص cheaper expensive pricey overpriced"
    ) or any(
        x in t
        for x in (
            "فوق ميزانيتي",
            "مش هقدر ادفع",
            "كتير عليا",
            "السعر عالي",
            "too much",
            "over budget",
        )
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


# Match complete words so that amounts do not change model names or order IDs.
_HUNDREDS = {
    "ميه": 100,
    "مايه": 100,
    "مائه": 100,
    "ميتين": 200,
    "ماتين": 200,
    "تلتميه": 300,
    "تلاتميه": 300,
    "ثلاثميه": 300,
    "اربعمائه": 400,
    "اربعميه": 400,
    "خمسمائه": 500,
    "خمسميه": 500,
    "خمسمايه": 500,
    "ستميه": 600,
    "سبعميه": 700,
    "تمنميه": 800,
    "تمانميه": 800,
    "تسعميه": 900,
}
_SMALL = "|".join(_HUNDREDS)
_NUMBER = re.compile(
    rf"\bب?(?:(الفين|الف|[1-9] (?:الاف|تلاف))(?: و *(نص|ربع|تلات تربع|{_SMALL}))?"
    rf"|({_SMALL}))(?: و *(خمسين))?\b"
)


def _amount(match):
    thousands, remainder, hundreds, fifty = match.groups()
    n = {"الف": 1, "الفين": 2}.get(thousands, 0)
    if thousands and thousands[0].isdigit():
        n = int(thousands[0])
    part = {"ربع": 250, "نص": 500, "تلات تربع": 750}.get(
        remainder, _HUNDREDS.get(hundreds or remainder, 0)
    )
    return str(1000 * n + part + (50 if fifty else 0))


def budget(t):
    t = _NUMBER.sub(_amount, t)
    span = re.search(r"(?:بين|من|from|between) +(\d+) +(?:و|لحد|الي|to|and) *(\d+)", t)
    if span and 0 < int(span[1]) < int(span[2]) <= 10_000_000:
        return int(span[2])
    m = re.search(
        r"(?:^|\s)(?:ميزانيتي|الميزانيه|ميزانيه|حدودي|معايا|سقفي|اخري|حدي|لحد|حدود|تحت|اقصي حد|بحد اقصي|اقل من|ما ?تزيدش عن|ما ?يزيدش عن|اوصل ل|up to|budget(?: of| is)?|under|below|at most|max|within)\b\s*(?:ل *)?(?:هي |حوالي |في حدود |ب)?(\d{1,8})\b",
        t,
    )
    if not m and objection(t) != "competitor":
        m = re.search(
            r"(?:^|\s)ب?(\d{3,8})(?=\s*(?:$|جنيه|ج|egp|بالشحن|بالتوصيل|شامل))", t
        )
    return int(m[1]) if m and 0 < int(m[1]) <= 10_000_000 else None


def shopping_numbers(t):
    """Read a selection, quantity and ceiling independently from normalized text."""
    # "ضيف رقم ٢" selects one item. "ضيف اتنين" sets the count.
    ordinal = re.search(r"\bرقم (واحد|اتنين|اثنين|تلاته|ثلاثه|[1-5])\b", t)
    counts = t if not ordinal else t[: ordinal.start()] + t[ordinal.end() :]
    numbers = [int(x) for x in re.findall(r"(?<![a-z0-9])\d{1,8}(?![a-z0-9])", counts)]
    ceiling = budget(t)
    qty = next((n for n in numbers if 0 < n <= 50 and n != ceiling), 1)
    if terms(counts) & terms("تلاته ثلاثه three"):
        qty = 3
    if terms(counts) & terms("اتنين قطعتين اثنين two"):
        qty = 2
    index = None
    if ordinal:
        value = ordinal[1]
        index = (
            int(value) - 1
            if value.isdigit()
            else {"واحد": 0, "اتنين": 1, "اثنين": 1, "تلاته": 2, "ثلاثه": 2}[value]
        )
    return index, numbers, qty, ceiling


@lru_cache(maxsize=14000)
def words(value):
    return frozenset(terms(value))


def label(p):
    return words(p["ar"] + " " + p["en"] + " " + p["sku"])


def tags(p):
    return label(p) | words(p["tags"])


def features(p):
    return tags(p) | words(p["description_ar"] + " " + p["description_en"])


_MODEL = re.compile(r"\b([a-z]+)\d+[a-z0-9]*\b")


@lru_cache(maxsize=6000)
def _name_codes(ar, en):
    return frozenset(m[0] for m in _MODEL.finditer(norm(ar + " " + en)))


def model_codes(p):
    # UUID segments in stock identifiers aren't model numbers.
    return _name_codes(p["ar"], p["en"])


def compact_models(items, t):
    """Join a split code only for a model family present in the catalog."""
    if not re.search(r"[a-z] \d", t):
        return t
    from .repository import filter_terms

    def compact(m):
        prefix = m[1]
        for p in items:
            if not any(_MODEL.fullmatch(code)[1] == prefix for code in model_codes(p)):
                continue
            if prefix == "max":
                # A plain "headphones max 100" is a budget. Treat Max as a
                # product family only alongside its brand.
                brand, aliases = filter_terms("brands", p.get("brand", ""))
                if prefix + m[2] not in model_codes(p) or not (brand | aliases) & terms(
                    t
                ):
                    continue
            return prefix + m[2]
        return m[0]

    return re.sub(r"\b([a-z]+) (\d+)\b", compact, t)


def named(items, t):
    """Return exact name/SKU matches, or resolve a catalog model before ranking.

    None means an unrecognized or ambiguous model. An empty list means a
    generic request that may use search or the last turn.
    """
    hay = " " + t + " "
    matched = []
    for p in items:
        names = [norm(p[k]) for k in ("sku", "ar", "en")]
        pos = [
            hay.index(prefix + x + " ")
            for x in names
            for prefix in (" ", " و", " ب")
            if x and prefix + x + " " in hay
        ]
        if pos:
            matched.append((min(pos), p))
    exact = [p for _, p in sorted(matched, key=lambda pair: pair[0])]
    if not items or not re.search(r"[a-z]\d", t):
        return exact

    codes = list(dict.fromkeys(m[0] for m in _MODEL.finditer(t)))
    if not codes or (exact and set(codes) <= set().union(*(label(p) for p in exact))):
        return exact

    from .repository import narrow

    pool = narrow(items, terms(t))
    matches = []
    for code in codes:
        candidates = [p for p in pool if code in model_codes(p)]
        if len(candidates) != 1:
            return None
        matches.append(candidates[0])
    if exact and any(p not in matches for p in exact):
        return None
    return matches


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
    # Use only the new preference after "بدل ... عايز ...". Spelling
    # corrections are search hints. Never use them for a cart write.
    t = re.sub(r"^بدل .+? (?:عايز|عاوز|محتاج) ", "", t)
    # The English price qualifier also occurs in product names.
    t = re.sub(r"\bmax (?=\d+\b)", "", t)
    vocabulary = set().union(*(tags(p) for p in items))
    tokens = terms(t)
    for word in list(tokens):
        if word not in vocabulary and word not in USE_WORDS and len(word) >= 4:
            plain = re.sub(r"([ء-ي])\1+", r"\1", word)
            if plain in vocabulary or plain in USE_WORDS:
                tokens.add(plain)
    found = {w for w in vocabulary & tokens if not w.isnumeric()}
    # Features in the prose can also be hard requirements.
    uses = set()
    for aliases, synonyms in USES:
        if tokens & aliases:
            uses.update(synonyms)
    found |= uses
    old = set(ctx.get("focus", []))
    # A small shop may have only one item of a given type. In the large
    # catalog, don't treat a unique model code as a whole product category.
    category = found - USE_WORDS
    if category and items and items[0].get("subcategory"):
        freq = Counter(k for p in items for k in category & tags(p))
        category = {k for k in category if freq[k] > 1}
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
        old -= USE_WORDS
        found -= USE_WORDS
        # Keep a new use mentioned after dropping the old requirement.
        if uses and (
            found or re.search(r"مش (?:ضروري|لازم|مهم) (?:عايز|عاوز|محتاج) ", t)
        ):
            ctx["uses"] = sorted(uses)
            found |= uses
    elif hard:
        must = terms(hard[1].split(" بس ")[0]) & set().union(
            *(features(p) for p in items)
        )
        must -= prior | terms("فيها فيه يكون تكون مع عندي it with have has")
        required = set(ctx.get("required", [])) | must
        if not required and uses:
            required = uses & vocabulary
        ctx["unverified"] = not (must or uses or prior & terms(hard[1]))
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
