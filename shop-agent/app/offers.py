"""Generate a single priced proposal. Persist no cart change until explicit acceptance."""

import re

from fastapi import HTTPException

from .brand import book, request_kind
from .catalog import catalog, money
from .commerce import quote, set_cart
from .db import now
from .needs import YES, compact_models, features, named, objection, paused, tags
from .retrieval import norm


def offers(c, cfg, s, text, plan):
    ctx = s["context"]
    t = norm(text)
    pending = ctx.pop("proposal", None)
    if paused(t) or plan.intent in ("handoff", "remove", "quantity", "status"):
        return
    mode = request_kind(t)
    counter = re.fullmatch(
        r"(?:(?:طب|ممكن|ينفع|خليها|خليه|اعملهالي|نعملها|هاخدها|how about|can you do)\s+){0,3}ب?\s*(\d{1,7})(?: جنيه| egp)?",
        t,
    )
    if counter and pending and pending["mode"] == "discount":
        mode = "discount"
    if objection(t) == "discount" or (
        pending
        and pending["mode"] == "discount"
        and t in ("كمان", "اخر كلام", "اكتر", "more", "any lower")
    ):
        mode = "discount"
    accept = t in YES or t in (
        "اقبل العرض",
        "وافق علي العرض",
        "accept offer",
        "طبق الخصم",
        "بدلها",
        "ضيف الاتنين",
    )
    if not (mode or (pending and accept)):
        return
    ctx.pop("offer", None)
    if plan.ceiling and mode != "discount":
        ctx["ceiling"] = plan.ceiling
    lang = s["lang"]

    def tr(a, b):
        return a if lang == "ar" else b

    def cash(n):
        return money(n, cfg, lang)

    b = book(c)
    rules = b["rules"]
    zone = ctx.get("zone", "")
    cart = s["cart"]
    cur = (s.get("quote") or {}).get("id")
    items = catalog(c)
    lookup = {p["sku"]: p for p in items}

    def reply(body, kind="clarify", **fields):
        return body, {
            "engine": "local",
            "kind": kind,
            "stage": "review" if kind == "cart" else "decision",
            "actions": ["review_cart", "check_stock", "preview_total"],
            **fields,
        }

    if pending and accept:
        stale = reply(
            tr(
                "العرض اتغيّر أو انتهى. راجع السعر والتوفر تاني.",
                "The offer changed or expired. Check the price and availability again.",
            )
        )
        if (
            "?" in text
            or "؟" in text
            or pending["version"] != b["version"]
            or pending["expires"] <= now()
            or pending["quote_id"] != cur
            or pending["zone"] != zone
        ):
            return stale
        try:
            proposed = quote(c, pending["cart"], cfg, zone, pending["grant"])
            if proposed != pending["summary"]:
                return stale
            q = set_cart(c, s, cfg, pending["cart"], grant=pending["grant"])
        except HTTPException:
            return stale
        ctx["last"] = [pending["sku"]]
        ctx["stage"] = "review"
        body = (
            tr("حدّثت السلة. الإجمالي بالشحن ", "Bag updated. Total with shipping ")
            + cash(q["total"])
            + tr(". راجعها قبل تأكيد الطلب.", ". Review it before placing the order.")
        )
        body, data = reply(
            body, "cart", accepted_offer=pending["mode"], skus=ctx["last"]
        )
        data["actions"].append("set_cart")
        return body, data
    if any(
        x in t for x in ("مش عايز", "بلاش", "من غير", "no thanks", "don t", "without")
    ):
        return
    picks = named(items, compact_models(items, t))
    if picks is None:
        return
    if not picks:
        ids = ctx.get("last", [])
        if len(cart) == 1 and (len(ids) != 1 or ids[0] not in cart):
            ids = list(cart)
        picks = [lookup[k] for k in ids if k in lookup]
    if len(picks) != 1:
        if mode == "discount" and not rules["discounts"]:
            return
        return reply(
            tr(
                "محتاج اسم المنتج عشان أراجع العرض المناسب.",
                "Which product should I check for you?",
            )
        )
    base = picks[0]
    key = base["sku"]
    qty = cart.get(key, 1)
    basket = {**cart, key: qty}
    grant = None
    target = base
    if mode == "discount":
        policy = next((d for d in rules["discounts"] if d["sku"] == key), None)
        if not policy:
            return
        if qty < policy["minimum"]:
            return reply(
                tr(
                    f"الخصم متاح من {policy['minimum']} قطع من نفس الصنف. الكمية لسه زي ما هي.",
                    f"This discount requires {policy['minimum']} units of that item. Your bag is unchanged.",
                )
            )
        maximum = min(
            base["price"] * policy["percent"] // 100, base["price"] - policy["floor"]
        )
        if maximum <= 0:
            return reply(
                tr("مفيش خصم متاح للصنف ده.", "No discount is available for that item.")
            )
        final = (
            pending and pending["mode"] == "discount" and pending["sku"] == key
        ) or any(x in t for x in ("اخر سعر", "اخرها", "best price", "final price"))
        amount = maximum if final else max(1, maximum // 2)
        if (
            counter
            and pending
            and pending["sku"] == key
            and pending["mode"] == "discount"
        ):
            requested = base["price"] - int(counter[1]) * 100
            amount = min(maximum, max(pending["grant"]["per_unit"], requested))
        grant = {
            "sku": key,
            "price": base["price"],
            "per_unit": amount,
            "version": b["version"],
            "expires": now() + 900,
        }
        old = (s["quote"] or {}).get("grant")
        if (
            old
            and old["sku"] == key
            and old["per_unit"] >= amount
            and old["expires"] > now()
            and old["version"] == b["version"]
        ):
            return reply(
                tr(
                    "الخصم ده مطبق بالفعل. راجع السلة.",
                    "Your bag already includes this discount.",
                ),
                "cart",
            )
        line = tr(
            f"أقدر أقدّم {base[lang]} بـ {cash(base['price'] - amount)} للقطعة. هتوفر {cash(amount * qty)} على {qty} قطعة.",
            f"I can offer {base[lang]} at {cash(base['price'] - amount)} each. You save {cash(amount * qty)} on {qty}.",
        )
    else:
        if (s.get("quote") or {}).get("grant"):
            return reply(
                tr(
                    "عندك خصم في السلة. راجع التعديل مع الفريق عشان ما تخسرهوش.",
                    "Your bag has a discount. Ask our team before changing the offer.",
                )
            )
        for l in rules["links"]:
            p = lookup.get(l["target"])
            if (
                not p
                or l["base"] != key
                or l["mode"] != mode
                or p["sku"] in cart
                or p["sku"] in ctx.get("rejected", [])
            ):
                continue
            if mode == "upgrade" and (
                p["price"] <= base["price"]
                or not set(ctx.get("required", [])) <= features(p)
                or set(ctx.get("exclude", [])) & tags(p)
            ):
                continue
            updated = basket.copy()
            if mode == "upgrade":
                del updated[key]
            updated[p["sku"]] = qty if mode == "upgrade" else 1
            try:
                check = quote(c, updated, cfg, zone)
            except HTTPException:
                continue
            if ctx.get("ceiling") and check["total"] > ctx["ceiling"] * 100:
                continue
            target = p
            basket = updated
            reason = l[lang]
            if mode == "upgrade":
                diff = cash((p["price"] - base["price"]) * qty)
                line = tr(
                    f"نبدّل {base[lang]} بـ {p[lang]} × {qty}، بفرق {diff} قبل الشحن.",
                    f"Replace {base[lang]} with {p[lang]} × {qty} for {diff} more before shipping.",
                )
            else:
                line = tr(
                    f"ممكن نضيف {p[lang]} بـ {cash(p['price'])} مع {base[lang]}.",
                    f"Add {p[lang]} for {cash(p['price'])} alongside {base[lang]}.",
                )
            line += " " + reason
            break
        else:
            return reply(
                tr(
                    "ملقيتش اقتراح مناسب للتوفر والميزانية دلوقتي. نكمّل بالاختيار الحالي؟",
                    "No suitable offer fits availability and budget. Keep your current choice?",
                )
            )
    try:
        q = quote(c, basket, cfg, zone, grant)
    except HTTPException:
        return reply(
            tr(
                "الكمية أو السعر اتغيّروا. راجع السلة.",
                "Availability or price changed. Review your bag.",
            )
        )
    if ctx.get("ceiling") and q["total"] > ctx["ceiling"] * 100:
        return reply(
            tr(
                "حتى بعد الخصم، الإجمالي بالشحن هيعدّي ميزانيتك. نشوف بديل أرخص؟",
                "The delivered total still exceeds your budget. Shall we look for a cheaper alternative?",
            )
        )
    ctx["proposal"] = {
        "mode": mode,
        "sku": target["sku"],
        "cart": basket,
        "summary": q,
        "version": b["version"],
        "quote_id": cur,
        "zone": zone,
        "grant": grant,
        "expires": now() + 900,
    }
    ctx["stage"] = "decision"
    lines = " · ".join(f"{x[lang]} × {x['qty']}" for x in q["lines"])
    body = (
        line
        + "\n"
        + lines
        + tr("\nبالشحن ", "\nDelivered ")
        + cash(q["total"])
        + tr(". أطبّق العرض في السلة؟", ". Apply this offer to your bag?")
    )
    body, data = reply(
        body,
        "search",
        offer_type=mode,
        skus=[target["sku"]],
        suggestions=[tr("اقبل العرض", "Accept offer"), tr("مش دلوقتي", "Not now")],
    )
    data["actions"].insert(
        0, "negotiate" if mode == "discount" else "recommend_" + mode
    )
    if mode == "discount":
        data["objection"] = "discount"
        if counter and int(counter[1]) * 100 < base["price"] - amount:
            body = (
                tr(
                    "السعر اللي طلبته أقل من المسموح لي. ",
                    "That is below my authorized price. ",
                )
                + body
            )
    return body, data


def suggest(c, cfg, s, data, rules):
    if (
        data.get("offer_type")
        or data.get("accepted_offer")
        or data.get("objection")
        or len(data.get("skus", [])) != 1
        or data["kind"] not in ("search", "cart")
    ):
        return
    if s["context"].get("stage") == "paused":
        return
    sku = data["skus"][0]
    for link in rules["links"]:
        if link["base"] != sku or link["target"] in s["cart"]:
            continue
        if link["mode"] == "upgrade" and data["kind"] != "search":
            continue
        if link["mode"] == "extra" and data["kind"] != "cart":
            continue
        p = next(
            (p for p in catalog(c) if p["sku"] == link["target"] and p["stock"]), None
        )
        if not p:
            continue
        ctx = s["context"]
        cart = s["cart"].copy()
        if link["mode"] == "upgrade":
            cart[p["sku"]] = cart.pop(sku, 1)
            if not set(ctx.get("required", [])) <= features(p) or set(
                ctx.get("exclude", [])
            ) & tags(p):
                continue
        else:
            cart[p["sku"]] = 1
        try:
            proposed = quote(c, cart, cfg, ctx.get("zone", ""))
        except HTTPException:
            continue
        if ctx.get("ceiling") and proposed["total"] > ctx["ceiling"] * 100:
            continue
        if p["sku"] in ctx.get("rejected", []) or (s.get("quote") or {}).get("grant"):
            continue
        data["suggested"] = {
            "mode": link["mode"],
            "sku": p["sku"],
            "why": link[s["lang"]],
        }
        text = (
            ("فيه موديل أعلى؟", "Any upgrade?")
            if link["mode"] == "upgrade"
            else ("إيه اللي يكمله؟", "What goes with it?")
        )
        data.setdefault("suggestions", []).append(text[s["lang"] == "en"])
        break
