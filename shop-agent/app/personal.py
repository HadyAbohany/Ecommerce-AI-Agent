"""Ground private purchase questions and personalized choices in the linked account."""

from collections import Counter
from dataclasses import replace

from .catalog import catalog, money
from .commerce import delivery_fee
from .customers import account, receipts
from .needs import budget, features, paused, tags
from .retention import preferences
from .retrieval import norm, terms


def intent(t):
    """Route account requests before calling a language or embedding provider."""
    words = set(t.split()) | terms(t)
    if paused(t) or words & {
        "موظف",
        "support",
        "human",
        "استرجاع",
        "ضمان",
        "ارجع",
        "الغاء",
        "cancel",
        "return",
        "warranty",
        "refund",
    }:
        return ""
    previous = bool(
        words
        & {
            "مشترياتي",
            "مشتريات",
            "اشتريته",
            "اشتريتها",
            "اشتريتهم",
            "اشتريت",
            "شريته",
            "شريتها",
            "بشتري",
            "purchases",
            "bought",
            "purchased",
        }
    ) or any(
        phrase in t
        for phrase in (
            "طلبات قديمه",
            "طلباتي القديمه",
            "طلباتي السابقه",
            "طلباتي قبل",
            "الطلبات السابقه",
            "اخر طلب",
            "اخر اوردر",
            "اخر حاجه جبتها",
            "جبت ايه",
            "طلبت ايه",
            "طلبت اي قبل",
            "شاري اي",
            "اشتري ايه قبل",
            "كنت جبت",
            "طلبتها قبل",
            "سجل الشراء",
            "purchase history",
            "previous orders",
            "past orders",
            "last order",
            "did i buy",
            "did i previously buy",
            "order history",
        )
    )
    personal = any(
        w in t
        for w in (
            "ذوقي",
            "اهتماماتي",
            "يناسبني",
            "يناسبوني",
            "المناسب ليا",
            "recommend something for me",
            "recommendations for me",
            "my taste",
            "my interests",
            "my recommendations",
            "based on my",
        )
    )
    recommend = bool(
        words
        & {
            "رشحلي",
            "رشح",
            "ترشحلي",
            "تنصحني",
            "اقترح",
            "recommend",
            "recommendations",
            "suggest",
            "suggestions",
        }
    )
    if previous and (recommend or personal):
        return (
            "both"
            if "ايه" in words
            or "what" in words
            or "ورشحلي" in t
            or "and recommend" in t
            else "recommend"
        )
    if (
        "reorder" in words
        or "buy again" in t
        or (previous and words & {"نفس", "تاني", "كرر", "again", "same"})
    ):
        return "repeat"
    if previous:
        if any(
            phrase in t
            for phrase in ("فين اخر طلب", "حاله اخر طلب", "track my last order")
        ):
            return ""
        return "history"
    if t in {
        "فاكرني",
        "ايه اهتماماتي",
        "اهتماماتي ايه",
        "my interests",
        "my preferences",
    }:
        return "profile"
    if (
        recommend
        and budget(t)
        and t.startswith(
            ("رشحلي حاجه في حدود", "رشحلي حاجه تحت", "recommend something under")
        )
    ):
        return "recommend"
    if (personal and not words & {"مش", "بلاش", "متستخدمش", "not", "never"}) or t in {
        "رشحلي",
        "رشحلي منتج",
        "رشحلي حاجه",
        "رشحلي منتجات",
        "رشحلي حاجه جديده",
        "رشحلي حاجه مناسبه",
        "رشحلي منتجات متاحه",
        "recommend something",
        "recommend an item",
        "recommend products",
        "what do you recommend",
        "recommend something new",
    }:
        return "recommend"
    return ""


def recommendations(items, customer, previous, profile, basket, *, strict=True):
    """Use category, subcategory, brand and price proximity, with diminishing repeat weight."""
    bought = set()
    names = set()
    category, kind, brand = Counter(), Counter(), Counter()
    by_sku = {p["sku"]: p for p in items}
    prices = []
    for i, order in enumerate(previous):
        for line in order["lines"]:
            bought.add(line["sku"])
            names.add(norm(line["en"]))
            p = {**by_sku.get(line["sku"], {}), **line}
            weight = (1 + min(2, line["qty"] - 1) * 0.15) / (1 + i * 0.35)
            if p.get("category"):
                category[p["category"]] += weight
            if p.get("subcategory"):
                kind[p["category"], p["subcategory"]] += weight
            if p.get("brand"):
                brand[p["brand"]] += weight
            prices.append(line["price"])
    profile = profile or {}
    interests = terms(profile.get("interests", ""))
    size = norm(profile.get("size", ""))
    candidates = []
    for index, p in enumerate(items):
        if not p["stock"] or p["sku"] in basket:
            continue
        if p["sku"] in bought or norm(p["en"]) in names:
            continue
        match = bool(interests & tags(p))
        if strict and ((size and size not in tags(p)) or (interests and not match)):
            continue
        cat = p.get("category")
        same_kind = kind[cat, p.get("subcategory")]
        same_brand = brand[p.get("brand")]
        preferred = bool(cat and cat == customer["category"])
        score = (
            12 * match
            + 6 * same_kind
            + 3 * category[cat]
            + 2.5 * preferred
            + 1.5 * same_brand
        )
        if not score:
            continue
        if prices:
            score += (
                max(min(price, p["price"]) / max(price, p["price"]) for price in prices)
                * 0.6
            )
        reason = (
            "saved"
            if match
            else "type"
            if same_kind
            else "category"
            if category[cat]
            else "favorite"
            if preferred
            else "brand"
        )
        candidates.append((score, index, p, reason))
    candidates.sort(key=lambda x: (-x[0], x[1]))
    picked = []
    used = set()
    for score, index, p, reason in candidates:
        name = norm(p["en"])
        if name not in used:
            used.add(name)
            picked.append((p, reason))
        if len(picked) >= 3:
            break
    return picked


def why(item, reason, ar):
    cat = item.get("category", "")
    kind = item.get("subcategory", "")
    brand = item.get("brand", "")
    explanations = {
        "saved": ("بيطابق اهتماماتك المحفوظة", "Matches your saved interests"),
        "type": (f"اشتريت قبل كده من فئة {kind}", f"You previously bought from {kind}"),
        "category": (
            f"من قسم {cat} اللي اشتريت منه قبل كده",
            f"You have shopped in {cat} before",
        ),
        "favorite": (f"من قسمك المفضّل {cat}", f"From your preferred category, {cat}"),
        "brand": (f"اشتريت من {brand} قبل كده", f"You have bought from {brand} before"),
    }
    return explanations[reason][0 if ar else 1]


def reply(c, cfg, s, t, request):
    if not request:
        return None
    customer = account(c, s)
    ar = s["lang"] == "ar"
    tr = lambda a, b: a if ar else b
    if not customer:
        if (
            request in ("history", "repeat", "both")
            or "مشترياتي" in t
            or "purchases" in t
        ):
            return tr(
                "افتح المساعد من حسابك بعد تسجيل الدخول في المتجر عشان أقدر أراجع مشترياتك. مش محتاج تبعت أي بيانات هنا.",
                "Open the assistant from your signed-in store account to access purchase history. Don't send account details here.",
            ), {"kind": "sign_in", "engine": "local", "actions": ["check_account"]}
        return None

    ctx = s["context"]
    profile = preferences(c, s)
    actions = ["read_purchase_history"]
    messages = []
    data = {
        "kind": "history",
        "engine": "local",
        "actions": actions,
        "show_orders": True,
    }
    if request == "profile":
        saved = (profile or {}).get("interests", "")
        size = (profile or {}).get("size", "")
        msg = tr("القسم المفضّل في حسابك ", "Your preferred category is ") + (
            customer["category"] or "—"
        )
        if saved or size:
            msg += (
                tr(" · اهتماماتك ", " · Interests ")
                + (saved or "—")
                + tr(" · المقاس ", " · Size ")
                + (size or "—")
            )
        return msg, dict(
            data,
            kind="preferences",
            actions=["read_preferences"],
            suggestions=[tr("رشحلي على ذوقي", "My recommendations")],
        )
    previous = receipts(c, customer)
    if request in ("both", "history", "repeat"):
        if not previous:
            messages.append(
                tr(
                    "لسه مفيش مشتريات مسجّلة على حسابك.",
                    "There are no recorded purchases on your account yet.",
                )
            )
        elif request != "repeat":
            last = "اخر" in t.split() or "last" in t.split()
            messages.append(
                tr(
                    "آخر طلب ليك" if last else "دي مشترياتك بالأسعار وقت الشراء",
                    "Your last order"
                    if last
                    else "Your purchases at their original prices",
                )
            )
            for order in previous[: 1 if last else 5]:
                currency = replace(cfg, currency=order["currency"])
                for line in order["lines"]:
                    amount = money(line["qty"] * line["price"], currency, s["lang"])
                    messages.append(
                        f"{order['date']} · {line[s['lang']]} × {line['qty']} · {amount}"
                    )
            if not last and len(previous) > 5:
                messages.append(
                    tr(
                        "باقي السجل في «طلباتي».",
                        "See My orders for your full history.",
                    )
                )
        if request == "history" or (not previous and request == "repeat"):
            ctx.pop("last", None)
            ctx.pop("pair", None)
            data["suggestions"] = [tr("رشحلي على ذوقي", "My recommendations")]
            if previous:
                data["suggestions"].append(tr("عايز نفس آخر طلب تاني", "Buy again"))
            return "\n".join(messages), data

    items = catalog(c)
    actions.extend(["search_catalog", "check_stock"])
    if request == "repeat":
        lookup = {p["sku"]: p for p in items}
        picks = []
        for line in previous[0]["lines"]:
            p = lookup.get(line["sku"])
            if not p or not p["stock"]:
                messages.append(
                    line[s["lang"]] + tr(" مش متاح حاليًا.", " is unavailable.")
                )
            else:
                picks.append(p)
        messages.append(
            tr(
                "السعر الحالي للقطعة، والسلة لسه زي ما هي."
                if picks
                else "مفيش منتج متاح من آخر طلب.",
                "Current unit prices. Your bag is unchanged."
                if picks
                else "No items from your last order are available.",
            )
        )
        picks = picks[:3]
        for p in picks:
            messages.append(f"{p[s['lang']]} · {money(p['price'], cfg, s['lang'])}")
    else:
        from .repository import narrow

        actions.extend(["read_preferences", "rank_recommendations"])
        cap = budget(t)
        if cap:
            ctx["ceiling"] = cap
            ctx["inclusive"] = bool(
                terms(t) & terms("شامل بالشحن بالتوصيل delivered including")
            )
        else:
            cap = ctx.get("ceiling")
        required = set(ctx.get("required", []))
        exclude = set(ctx.get("exclude", []))

        def allowed(p):
            cost = p["price"]
            if ctx.get("inclusive"):
                cost += delivery_fee(cfg, cost, ctx.get("zone", ""))
            return (
                (not cap or cost <= cap * 100)
                and required <= features(p)
                and not exclude & tags(p)
                and p["sku"] not in ctx.get("rejected", [])
            )

        pool = [p for p in narrow(items, terms(t)) if allowed(p)]
        matches = recommendations(pool, customer, previous, profile, s["cart"])
        picks = [p for p, _ in matches]
        if not picks:
            messages.append(
                tr(
                    "ملقيتش ترشيح جديد متاح يناسب تفضيلاتك والميزانية. تحب تدور في قسم تاني؟",
                    "No new in-stock matches for your preferences and budget. Try another category?",
                )
            )
        for p, reason in matches:
            messages.append(
                f"{p[s['lang']]} · {money(p['price'], cfg, s['lang'])}\n{why(p, reason, ar)}."
            )
    for field in ("pair", "last", "asking", "alternative", "waiting_for"):
        ctx.pop(field, None)
    if picks:
        data["kind"] = "search"
        data["stage"] = ctx["stage"] = "recommendation"
        data["skus"] = ctx["last"] = [p["sku"] for p in picks]
        if len(picks) > 1:
            ctx["pair"] = ctx["last"]
            data["suggestions"] = [
                tr("قارن بينهم", "Compare them"),
                tr("ضيف الأول", "Add the first"),
            ]
        else:
            data["suggestions"] = [tr("ضيف الأول", "Add the first")]
    return "\n".join(messages), data
