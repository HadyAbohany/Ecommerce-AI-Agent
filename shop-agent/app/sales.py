"""Sales dialogue and pricing. Only the shopper's explicit input can edit a cart."""

from fastapi import HTTPException
from sqlalchemy import select

from .catalog import catalog, money
from .commerce import delivery_fee, quote, set_cart
from .db import now, one, shop
from .needs import (
    YES,
    compact_models,
    features,
    named,
    near,
    objection,
    priorities_for,
    resolve_uses,
    shopping_numbers,
    signals,
    tags,
    use_reason,
)
from .retrieval import norm, policy, terms
from .search import ranked

SHIPPING = terms("shipping شحن توصيل delivery")
WARRANTY = terms("ضمان warranty")
RETURNS = terms("استرجاع ارجع ابدل استبدال تبديل exchange return returns")
ADD = terms(
    "اضف زود حطها ضيفها ضيفه اضيف ضيف ضيفلي حط حطلي اشتري اطلب احجز add buy purchase واحده واحد قطعه قطع اتنين قطعتين اثنين تلاته ثلاثه one two three this it دا المنتج السله سلتي cart bag to please ده دي خلاص"
)


def articles(docs, query, plan, similarity, concern):
    """Retrieve independent sections, preserving the merchant's actual text."""
    hits = []
    for i in [plan.topic, *plan.topics]:
        if (
            "read_policy" in plan.tools
            and i is not None
            and 0 <= i < len(docs)
            and docs[i] not in hits
        ):
            hits.append(docs[i])
    intent_words = set(query)
    if concern == "deadline":
        intent_words |= SHIPPING
    if intent_words & terms("ضمانه ضمانها الضمانات"):
        intent_words |= WARRANTY
    if intent_words & terms("ارجعها ارجعه ابدلها ابدله"):
        intent_words |= RETURNS
    if concern == "trust" and not intent_words & RETURNS:
        intent_words |= WARRANTY
    if any(d.get("group") for d in docs):
        from .repository import related_sections

        for doc in related_sections(docs, intent_words):
            if doc not in hits:
                hits.append(doc)
        docs = [d for d in docs if not d.get("group")]
    for d in docs:
        keywords = terms(d["title"] + " " + d["tags"])
        if intent_words & keywords and d not in hits:
            hits.append(d)
    if docs and not hits:
        top = policy(docs, intent_words, plan, similarity)
        if top:
            hits.append(top)
    return hits[:5]


def consult(c, cfg, s, text, plan, engine, similarity, offer):
    lang = s["lang"]
    ctx = s["context"]
    t = norm(text)
    items = catalog(c)
    compact = compact_models(items, t)
    if compact != t:
        # A split model number must never become a budget or quantity.
        _, _, plan.quantity, plan.ceiling = shopping_numbers(compact)
        t = compact
    raw = terms(t)
    tr = lambda a, b: a if lang == "ar" else b
    cash = lambda n: money(n, cfg, lang)
    tools = []
    meta = {}
    concern = objection(t) or plan.objection
    if any(x in t for x in ("من الاول", "ابدا من جديد", "start over", "reset search")):
        profile = ctx.get("profile_id")
        ctx.clear()
        if profile:
            ctx["profile_id"] = profile
    if any(x in t for x in ("بدون ميزانيه", "اي سعر", "no budget", "no limit")):
        ctx.pop("ceiling", None)
        ctx.pop("inclusive", None)
    # A price constraint and a question about delivery fees are different.
    inclusive = bool(
        set(t.split())
        & {"بالشحن", "شامل", "شامله", "بالتوصيل", "delivered", "including", "shipped"}
    )
    refine_budget = bool(
        (ctx.get("focus") or ctx.get("last"))
        and not s["cart"]
        and (
            plan.ceiling
            or (
                ctx.get("ceiling")
                and inclusive
                and not raw & {"بكام", "كام", "كم", "much"}
                and "?" not in text
                and "؟" not in text
            )
        )
    )
    if plan.ceiling:
        ctx["ceiling"] = plan.ceiling
        ctx["inclusive"] = inclusive
    elif refine_budget:
        ctx["inclusive"] = True
    cap = ctx.get("ceiling")
    zone = next(
        (name for name in cfg.zones if norm(name) in t or terms(name) & raw), None
    )
    if zone:
        ctx["zone"] = zone
    if ctx.get("zone") not in cfg.zones:
        ctx.pop("zone", None)
    zone = ctx.get("zone", "")

    def budget_price(p):
        price = p["price"]
        if ctx.get("inclusive"):
            price += delivery_fee(cfg, price, zone)
        return price

    def fits(p):
        return not cap or budget_price(p) <= cap * 100

    def finish(body, kind="search", stage="recommendation", picks=(), quick=()):
        if picks:
            meta["skus"] = ctx["last"] = [p["sku"] for p in picks]
            if ctx.get("alternative") not in ctx["last"]:
                ctx.pop("alternative", None)
            ctx.pop("asking", None)
        if quick:
            meta["suggestions"] = list(quick)
        if concern:
            ctx["objection"] = meta["objection"] = concern
        elif picks:
            ctx.pop("objection", None)
        ctx["stage"] = stage
        return body, dict(kind=kind, stage=stage, engine=engine, actions=tools, **meta)

    def ask(ar, en):
        ctx["asking"] = "need"
        return finish(tr(ar, en), "clarify", "discovery")

    def add(p, n):
        if not fits(p):
            return ask(
                "سعر القطعة أعلى من الميزانية اللي حددتها. تحب تغيّر الميزانية ولا ندوّر على حاجة أوفر؟",
                "That item exceeds your budget. Change the budget or look for a cheaper option?",
            )
        cart = s["cart"].copy()
        cart[p["sku"]] = cart.get(p["sku"], 0) + n
        try:
            q = set_cart(c, s, cfg, cart)
        except HTTPException:
            return finish(
                tr(
                    "الكمية المطلوبة مش متاحة أو السلة كاملة. السلة زي ما هي.",
                    "Quantity unavailable or bag full. Your bag is unchanged.",
                ),
                "stock",
                "decision",
                [p],
            )
        tools.extend(["set_cart", "review_cart"])
        if p["sku"] == ctx.get("alternative"):
            meta["accepted_alternative"] = ctx.pop("alternative")
        return finish(
            tr(
                f"ضفت {p[lang]} × {n} للسلة. إجمالي السلة بالشحن {cash(q['total'])}.\nراجع بيانات التوصيل وأكّد الطلب عشان يتسجّل.",
                f"Added {p[lang]} × {n}. Bag total with shipping {cash(q['total'])}.\nReview delivery details and confirm to place the order.",
            ),
            "cart",
            "review",
            [p],
        )

    lookup = {p["sku"]: p for p in items}
    last = [lookup[k] for k in ctx.get("last", []) if k in lookup]
    specific = named(items, t)
    if specific is None:
        # Don't let an unknown model fall back to an earlier shopping choice.
        for key in ("last", "pair", "waiting_for", "alternative"):
            ctx.pop(key, None)
        return ask(
            "محتاج اسم الموديل كامل أو كود المنتج عشان أتأكد من الاختيار.",
            "Please give the full model name or SKU so I can identify it.",
        )
    ready = t in (
        "خلاص هاتها",
        "خلاص عايزها",
        "عايزها",
        "هاخد دي",
        "هات دي",
        "تمام هاخدها",
        "هاخد دا",
        "محتاجها",
        "خلاص هاخده",
        "يلا نشتري",
        "يلا بينا",
        "ماشي ضيفها",
        "تمام ضيفها",
        "let s buy it",
        "i want it",
    )
    if (t in YES or ready) and (offer or not ready):
        if offer and ("?" in text or "؟" in text):
            return ask(
                "لو حابب تضيف المنتج، اختار اسمه أو اكتب ضيفه للسلة.",
                "To add the item, select it or say add it to my bag.",
            )
        if offer:
            p = lookup.get(offer["sku"])
            tools.append("check_stock")
            if (
                p
                and offer["expires"] > now()
                and offer["cart"] == s["cart"]
                and offer["price"] == p["price"]
                and offer["zone"] == zone
                and offer["currency"] == cfg.currency
                and p["stock"] > s["cart"].get(p["sku"], 0)
            ):
                try:
                    preview = preview_add(
                        c,
                        s,
                        cfg,
                        {**s["cart"], p["sku"]: s["cart"].get(p["sku"], 0) + 1},
                        zone,
                    )
                    tools.append("preview_total")
                    if preview["total"] == offer["total"]:
                        return add(p, 1)
                except HTTPException:
                    pass
            return ask(
                "العرض اتغيّر أو انتهى. السلة زي ما هي. تحب نراجع السعر والتوفر من جديد؟",
                "That offer changed or expired. Your bag is unchanged. Shall we check the item again?",
            )
        if s["cart"]:
            tools.append("review_cart")
            return finish(
                tr(
                    "راجع السلة وبيانات التوصيل قبل تأكيد الطلب.",
                    "Review your bag and delivery details before you confirm.",
                ),
                "cart",
                "review",
            )
        return ask(
            "تقصد أنهي منتج؟ اختار اسمه عشان نراجع التفاصيل.",
            "Which product do you mean? Select it to review the details.",
        )
    if t in ("من الاول", "ابدا من جديد", "start over", "reset search"):
        return ask("تمام، بتدور على إيه؟", "What would you like to find?")
    if any(
        x in t
        for x in (
            "بلغني",
            "نبهني",
            "عرفني اول ما تتوفر",
            "عرفني لما تتوفر",
            "ابعتلي لما ترجع",
            "ابعتلي لما يتوفر",
            "فكرني لما",
            "notify me",
            "back in stock alert",
            "مش عايز تنبيه",
            "متبلغنيش",
            "بلاش تنبيه",
            "don t notify",
            "do not notify",
            "الغ التنبيه",
            "الغي التنبيه",
            "stop alerts",
        )
    ):
        from .service import watch

        return watch(c, s, specific or last, t, finish, tr, tools)
    if (
        plan.intent == "add"
        and not (len(specific) == 1 and not specific[0]["stock"])
        and not concern
        and not (
            raw & terms("لو هل ينفع ممكنش متضيفش تضيفش مستحيل if can could not never")
        )
        and "؟" not in text
        and "?" not in text
    ):
        tools.append("search_catalog")
        possible = specific
        if not possible and plan.index is not None:
            possible = last[plan.index : plan.index + 1]
        elif not possible:
            residual = {w for w in raw - ADD if not w.isnumeric()}
            possible = [p for p in items if residual <= tags(p)] if residual else last
        if len(possible) == 1:
            return add(possible[0], plan.quantity)
        return ask(
            "تقصد أنهي منتج؟ اكتب اسمه أو اختاره من الكروت.",
            "Which product? Please name it or choose a card.",
        )
    docs = one(c, select(shop))["knowledge"]
    query = raw | terms(plan.query)
    docs = articles(docs, query, plan, similarity, concern)
    if inclusive and (plan.ceiling or refine_budget) and concern != "deadline":
        # A shipping-inclusive limit doesn't request the full delivery timetable.
        docs = [
            d
            for d in docs
            if not (
                d.get("group") == "shipping_policy"
                and "Delivery Times by Region" in d["title"]
                and not raw & terms("امتي موعد مده هيوصل when long days")
            )
        ]
    chunks = []
    if docs:
        meta["sources"] = [d["title"] for d in docs]
        meta["source"] = " · ".join(meta["sources"])
        for d in docs:
            tools.append("read_policy")
            if (
                d.get("group") == "faq"
                and "Payment Methods" in d["title"]
                and not cfg.payment_url
            ):
                chunks.append(
                    tr(
                        "في التجربة دي الدفع عند الاستلام فقط. ما تبعتش بيانات بطاقتك في الشات.",
                        "This demo supports cash on delivery only. Do not send card details here.",
                    )
                )
            else:
                chunks.append(d[lang])
    shipping = bool(query & SHIPPING) or any(terms(d["tags"]) & SHIPPING for d in docs)
    if concern == "deadline" and not docs:
        chunks.append(
            tr(
                "مفيش ميعاد شحن معتمد عندي. الفريق يقدر يراجعه.",
                "I don't have a verified delivery estimate. Our team can check.",
            )
        )
    if concern == "deadline":
        chunks.insert(
            0,
            tr(
                "فاهم إن التوقيت مهم. مقدرش أضمن يوم وصول محدّد.",
                "I understand timing matters. I can’t guarantee a specific delivery day.",
            ),
        )
    if concern == "trust":
        if raw & terms("اصلي اصليه genuine original"):
            chunks.append(
                tr(
                    "مفيش إثبات أصالة عندي. الضمان لوحده ما يثبتش الأصالة.",
                    "I can't verify authenticity from the warranty alone.",
                )
            )
        chunks.insert(
            0,
            tr(
                "من حقك تتأكد قبل ما تقرر. أقدر أوضّح لك المكتوب عندنا بس.",
                "It makes sense to check first. I can only confirm the details we have on file.",
            ),
        )
        if not docs:
            chunks.append(
                tr(
                    "مفيش سياسة مؤكدة عندي للنقطة دي. تقدر تطلب موظف.",
                    "I don't have a verified policy on that. You can ask the team.",
                )
            )
    if shipping:
        zone_label = f" ({zone})" if zone else ""
        fee = cash(cfg.zones.get(zone, cfg.shipping))
        line = tr(
            f"رسوم التوصيل{zone_label} {fee}.", f"Delivery fee{zone_label} {fee}."
        )
        if cfg.free_at:
            line += (
                tr(" الشحن مجاني من ", " Free delivery from ") + cash(cfg.free_at) + "."
            )
        if cfg.zones and not zone:
            line += tr(
                " اختار منطقتك لمراجعة الرسوم.", " Select a zone to verify the rate."
            )
        chunks.append(line)
    found = signals(
        t + " " + plan.purpose if plan.purpose and not specific else t,
        items,
        ctx,
        specific,
    )
    if ctx.get("unverified") and (found or not chunks):
        return finish(
            tr(
                "المواصفات عندي مش بتأكد الشرط ده. تحب موظف يراجعه؟",
                "I can't verify that requirement from the specifications. Ask the team to check?",
            ),
            "clarify",
            "discovery",
            quick=[tr("كلّم موظف", "Human support")],
        )
    if raw & terms("هديه gift present") and not found:
        return ask(
            "الشخص اللي هتجيب له الهدية بيحب يعمل إيه في يومه؟",
            "What does the person you're shopping for like doing?",
        )
    focus = set(ctx.get("focus", []))
    category = set(ctx.get("category", []))
    required = set(ctx.get("required", []))
    exclude = set(ctx.get("exclude", []))
    model = [lookup[k] for k in dict.fromkeys(plan.skus) if k in lookup]
    if (
        not concern
        and ctx.get("objection") in ("price", "discount", "competitor")
        and any(x in t for x in ("مش لازم", "مش ضروري", "مش مهم", "optional"))
    ):
        concern = "price"
    price = concern in ("price", "discount", "competitor")
    cheaper = price and bool(last or specific)
    if len(specific) > 1 and "ولا" in raw:
        plan.intent = "compare"
    comparison = plan.intent == "compare"
    details = (
        ready
        or bool(
            raw
            & terms(
                "سعرها سعره مواصفات تفاصيل مميزاتها مميزاته تفاصيلها اختار هاخدها هاخده details more total اجمالي"
            )
        )
        or t in ("بكام", "بكام دي", "how much", "how much is it", "why", "اشمعني")
    )
    if concern in ("trust", "deadline") and not (found or specific or model):
        return finish(
            "\n".join(chunks),
            "policy",
            "objection",
            quick=[tr("كلّم موظف", "Human support")],
        )
    if (
        chunks
        and not refine_budget
        and not (
            found or model or specific or comparison or price or plan.index is not None
        )
    ):
        if shipping and (s["cart"] or len(last) == 1):
            try:
                basket = s["cart"] or {last[0]["sku"]: 1}
                q = quote(
                    c,
                    basket,
                    cfg,
                    zone,
                    (s["quote"] or {}).get("grant"),
                    (s["quote"] or {}).get("rate")
                    if (s["quote"] or {}).get("zone", "") == zone
                    else None,
                )
                tools.append("review_cart" if s["cart"] else "preview_total")
                chunks.append(
                    (
                        tr("إجمالي السلة بالشحن ", "Bag total delivered ")
                        if s["cart"]
                        else last[0][lang] + tr(" بالشحن ", " delivered ")
                    )
                    + cash(q["total"])
                    + "."
                )
            except HTTPException:
                chunks.append(
                    tr(
                        "التوفر اتغيّر. راجع السلة.",
                        "Availability changed. Check your bag.",
                    )
                )
        return finish(
            "\n".join(chunks), "policy", "objection" if concern else "support"
        )
    if (
        concern == "hesitation"
        and not found
        and ctx.get("pair")
        and raw & terms("محتار unsure worth مستاهله")
    ):
        plan.intent = "compare"
        comparison = True
    elif concern == "hesitation" and not found:
        return finish(
            tr(
                "إيه اللي مخلّيك متردد أكتر، السعر ولا إن المنتج يناسب استخدامك؟",
                "What’s holding you back most, the price or whether it fits your needs?",
            ),
            "clarify",
            "objection",
            quick=[tr("السعر غالي", "Too expensive"), tr("قارن بينهم", "Compare them")],
        )
    if plan.index is not None and not specific:
        specific = last[plan.index : plan.index + 1]
        if not specific:
            return ask("تقصد أنهي منتج بالاسم؟", "Which product do you mean?")
    if (
        not last
        and not (found or model or specific)
        and (details or plan.intent == "stock")
    ):
        return ask("أنهي منتج تحب أراجع تفاصيله؟", "Which product should I check?")
    if price and not (last or found or specific):
        return ask(
            "خلّينا نشوف المتاح بالسعر المناسب ليك. بتدور على أنهي منتج؟",
            "Let's look at options in your range. Which product are you considering?",
        )
    if not (found or specific or model or focus or comparison) and (
        plan.ceiling or raw & terms("رشحلي رشح اقترح recommend suggest")
    ):
        return ask(
            "بتدور على منتج لإيه؟ هضيّق الاختيارات حسب استخدامك.",
            "What will you use it for? I’ll narrow down the options.",
        )
    if not (
        found
        or specific
        or model
        or price
        or plan.ceiling
        or refine_budget
        or plan.index is not None
        or details
        or plan.intent in ("compare", "stock")
        or raw
        & terms(
            "كتالوج منتجات منتجاتكم المنتجات وريني products catalog browse show بديل تاني غيرها another alternative"
        )
    ):
        if plan.intent == "clarify":
            return ask(
                "إيه أهم حاجة محتاجها في المنتج؟",
                "What matters most to you in the product?",
            )
        return finish(
            tr(
                "معنديش معلومة موثّقة عن ده. اكتب اسم المنتج أو اطلب موظف.",
                "I don't have verified information on that. Share a product name or ask our team.",
            ),
            "unanswered",
            "discovery",
        )
    tools.extend(["search_catalog", "check_stock"])
    base = (specific or last or [None])[0]
    alternate = bool(raw & terms("غيرها غيره بديل بدائل alternative another")) and base
    if comparison and not (found or specific or model) and ctx.get("pair"):
        pool = [lookup[k] for k in ctx["pair"] if k in lookup]
    elif comparison and not (found or specific or model) and len(last) > 1:
        pool = last
    elif specific and not (cheaper or alternate):
        pool = specific
    elif (
        (details or plan.intent == "stock") and last and not (found or model or cheaper)
    ):
        pool = last
    else:
        pool = ranked(items, focus | found | query)
        if not pool and not focus and not found:
            pool = items
        if model and not cheaper:
            pool = model
        if found and items and items[0].get("subcategory"):
            from .repository import narrow

            allowed = {p["sku"] for p in narrow(items, found)}
            pool = [p for p in pool if p["sku"] in allowed]
        if category:
            matches = [p for p in pool if category <= tags(p)]
            pool = matches or [p for p in pool if category & tags(p)]
        if refine_budget and not found:
            previous = lookup.get(ctx.get("alternative"))
            if previous:
                # A different brand can replace a sold-out item. Recheck the
                # same product type even after a prior budget had no matches.
                pool = [
                    p
                    for p in items
                    if near(p, previous) and p["sku"] not in ctx.get("rejected", [])
                ]
                pool.sort(key=lambda p: (p["sku"] != previous["sku"], p["price"]))
            elif last:
                pool = [p for p in pool if any(near(p, prev) for prev in last)]
        if cheaper or alternate:
            pool = [
                p
                for p in items
                if near(p, base)
                and p["sku"] != base["sku"]
                and (not cheaper or p["price"] < base["price"])
            ]
    sold = next((p for p in pool if not p["stock"]), None)
    if sold and (specific or not any(p["stock"] for p in pool)):
        base = sold
        ctx["waiting_for"] = sold["sku"]
        meta["unavailable"] = sold["sku"]
        chunks.append(tr(f"{sold[lang]} نفد حاليًا.", f"{sold[lang]} is sold out."))
        pool = [p for p in items if near(p, sold) and p["stock"]]
        alternate = True
    if cheaper or alternate:
        tools.append("find_alternatives")
        ctx["rejected"] = list(dict.fromkeys([*ctx.get("rejected", []), base["sku"]]))[
            -8:
        ]
        pool = [p for p in pool if p["sku"] not in ctx["rejected"]]
    pool = [
        p
        for p in pool
        if p["stock"]
        and required <= features(p)
        and not exclude & tags(p)
        and (
            fits(p) or (specific and not alternate and not cheaper and not plan.ceiling)
        )
    ]
    if price and base and not pool:
        chunks.append(
            tr("السعر الحالي لـ ", "Current price of ")
            + base[lang]
            + " · "
            + cash(base["price"])
            + "."
        )
    if concern == "discount":
        chunks.insert(
            0,
            tr(
                "معنديش خصم معتمد أقدر أوعدك بيه.",
                "I don't have an approved discount to offer.",
            ),
        )
    elif concern == "competitor":
        chunks.insert(
            0,
            tr(
                "معنديش تفاصيل عرض المتجر التاني عشان أضمن إنه نفس الموديل والضمان.",
                "I can’t verify the other store’s model or warranty.",
            ),
        )
    elif cheaper:
        chunks.insert(0, tr("فاهم إن السعر فارق معاك.", "I hear you on price."))
    if not pool:
        if cap and (refine_budget or plan.ceiling):
            # A subsequent "add it" can't refer back to an over-budget pick.
            ctx.pop("last", None)
            ctx.pop("pair", None)
            if len(last) == 1 and not fits(last[0]) and not found:
                previous = last[0]
                total = budget_price(previous)
                label = tr(" بالشحن", " delivered") if ctx.get("inclusive") else ""
                diff = cash(total - cap * 100)
                chunks.append(
                    tr(
                        f"{previous[lang]}{label} بـ {cash(total)}، أعلى من ميزانيتك بـ {diff}.",
                        f"{previous[lang]}{label} costs {cash(total)}, {diff} over budget.",
                    )
                )
        if required or cheaper or alternate:
            chunks.append(
                tr(
                    "ملقيتش بديل متاح بالشروط دي. إيه الشرط اللي ممكن نغيّره؟",
                    "No available alternative matches those requirements. Which constraint could change?",
                )
            )
        else:
            chunks.append(
                tr(
                    "ملقيتش اختيار متاح في الحدود دي. إيه أكتر حاجة تهمك في المنتج؟",
                    "No in-stock match in that range. What matters most to you?",
                )
            )
        return finish(
            "\n".join(chunks),
            "clarify",
            "objection" if concern else "discovery",
            quick=[tr("بلغني لما يتوفر", "Notify me when available")]
            if meta.get("unavailable")
            else [],
        )
    priorities = set(ctx.get("uses", []))
    if priorities and not (specific or comparison or cheaper or alternate or details):
        relevant, conflict = resolve_uses(pool, priorities)
        if conflict:
            options = priorities_for(relevant, lang)
            ctx["last"] = [p["sku"] for p in relevant[:3]]
            return finish(
                tr(
                    "ملقيتش منتج متاح مواصفاته بتأكد كل الاستخدامات دي مع بعض. أنهي استخدام أهم ليك؟",
                    "No available item confirms every use together. Which one matters most?",
                ),
                "clarify",
                "discovery",
                relevant[:3],
                options,
            )
        if relevant:
            pool = relevant
        elif not model:
            return ask(
                "ملقيتش اختيار متاح مناسب للاستخدام ده في الحدود دي. تحب نغيّر الميزانية ولا الاستخدام؟",
                "No available match for that use in your range. Which constraint could change?",
            )
    if cheaper or alternate:
        pool.sort(
            key=lambda p: (
                -len(priorities & features(p)),
                -len(tags(base) & tags(p)),
                p["price"],
            )
        )
        ctx["pair"] = [base["sku"], pool[0]["sku"]]
        ctx["alternative"] = pool[0]["sku"]
        meta["alternative_for"] = base["sku"]
        pool = pool[:1]
    elif raw & terms("ارخص cheapest"):
        pool.sort(key=lambda p: p["price"])
    elif not (specific or comparison or details or price) and raw & terms(
        "رشحلي رشح اقترح recommend suggest"
    ):
        # Personalize only within the shopper's already-filtered candidates.
        from .customers import account, receipts
        from .personal import recommendations, why
        from .retention import preferences

        customer = account(c, s)
        if customer:
            matches = recommendations(
                pool,
                customer,
                receipts(c, customer),
                preferences(c, s),
                s["cart"],
                strict=False,
            )
            if matches:
                pool = [item for item, reason in matches]
                tools.extend(["read_purchase_history", "rank_recommendations"])
                chunks.append(why(*matches[0], lang == "ar") + ".")
    picks = pool[:3]
    return present(
        c,
        cfg,
        s,
        plan,
        concern,
        tools,
        finish,
        tr,
        cash,
        chunks,
        picks,
        base,
        meta,
        priorities,
    )


def present(
    c,
    cfg,
    s,
    plan,
    concern,
    tools,
    finish,
    tr,
    cash,
    chunks,
    picks,
    base,
    meta,
    priorities,
):
    ctx = s["context"]
    lang = s["lang"]
    p = picks[0]
    sku = p["sku"]
    name = p[lang]
    kind = plan.intent if plan.intent in ("compare", "stock") else "search"
    stage = "objection" if concern else "recommendation"
    replies = []
    if meta.get("unavailable"):
        replies.append(tr("بلغني لما يتوفر", "Notify me when available"))
    if len(picks) > 1:
        ctx["pair"] = [x["sku"] for x in picks]
        if kind == "compare":
            tools.append("compare_products")
            low = min(picks, key=lambda x: x["price"])
            high = max(picks, key=lambda x: x["price"])
            diff = cash(high["price"] - low["price"])
            chunks.append(
                tr(
                    f"مقارنة سريعة. {low[lang]} أوفر من {high[lang]} بـ {diff}.",
                    f"Quick comparison. {low[lang]} costs {diff} less than {high[lang]}.",
                )
                if low["price"] != high["price"]
                else tr(
                    "مقارنة بين اختيارات بنفس السعر.",
                    "These options have the same price.",
                )
            )
        for item in picks:
            line = f"{item[lang]} · {cash(item['price'])}"
            if kind == "compare":
                line += "\n" + item["description_" + lang]
            if kind == "stock":
                line += tr(" · متاح", " · In stock")
            chunks.append(line)
        if kind == "compare":
            chunks.append(
                tr("أنهي واحد أقرب لاحتياجك؟", "Which one fits your needs best?")
            )
            replies.extend([tr("الأول", "First"), tr("التاني", "Second")])
        elif not ctx.get("uses"):
            stage = "discovery"
            chunks.append(
                tr("هتستخدمه في إيه أكتر حاجة؟", "What will you use it for most?")
            )
            replies.extend(priorities_for(picks, lang))
            replies.append(tr("قارن بينهم", "Compare them"))
        else:
            chunks.append(
                tr("تحب تعرف الفرق بينهم؟", "Would you like to compare the features?")
            )
            replies.append(tr("قارن بينهم", "Compare them"))
        return finish("\n".join(chunks), kind, stage, picks, replies)
    if meta.get("alternative_for"):
        tools.append("compare_products")
        delta = p["price"] - base["price"]
        change = (
            tr("بنفس سعر", "at the same price as")
            if not delta
            else (
                tr("أوفر من", "cheaper than")
                if delta < 0
                else tr("أغلى من", "more expensive than")
            )
        )
        diff = (tr(" بـ ", " by ") + cash(abs(delta))) if delta else ""
        chunks.append(
            tr(
                f"{name} {change} {base[lang]}{diff}.",
                f"{name} is {change} {base[lang]}{diff}.",
            )
        )
        if priorities and not priorities & features(p):
            purpose = use_reason(base, priorities, lang)
            chunks.append(
                tr(
                    f"لو بتشتريه {purpose}، الميزة دي مذكورة في {base[lang]} ومش مؤكدة في {name}.",
                    f"Only {base[lang]} lists that use. I can't confirm it for {name}.",
                )
                if purpose
                else tr(
                    "مواصفات البديل مش بتأكد نفس الاستخدام.",
                    "The same use isn't confirmed for the alternative.",
                )
            )
    reason = use_reason(p, priorities, lang)
    if reason:
        intro = tr(reason + "، أرشّح لك ", "My pick " + reason + " is ")
    elif meta.get("alternative_for"):
        intro = ""
    else:
        intro = tr("أرشّح لك ", "My pick is ") if kind == "search" else ""
    chunks.append(
        intro + name + " · " + cash(p["price"]) + tr(" · متاح", " · In stock")
    )
    if p["description_" + lang]:
        chunks.append(p["description_" + lang])
    cart = s["cart"].copy()
    cart[sku] = cart.get(sku, 0) + 1
    zone = ctx.get("zone", "")
    try:
        q = preview_add(c, s, cfg, cart, zone)
        tools.append("preview_total")
    except HTTPException:
        chunks.append(
            tr(
                "راجع الكمية والتوفر في السلة قبل الإضافة.",
                "Check your bag quantities before adding another item.",
            )
        )
        return finish("\n".join(chunks), "cart", "review", picks, replies)
    if s["cart"]:
        chunks.append(
            tr(
                "لو ضفنا قطعة، إجمالي السلة بالشحن ",
                "With one more, your bag total delivered would be ",
            )
            + cash(q["total"])
            + "."
        )
    else:
        chunks.append(tr("بالشحن ", "Delivered ") + cash(q["total"]) + ".")
    if ctx.get("ceiling") and ctx["ceiling"] * 100 < q["total"] and not s["cart"]:
        chunks.append(
            tr(
                "الإجمالي بالشحن أعلى من ميزانيتك. تحب ندوّر على اختيار أوفر؟",
                "The delivered total is over budget. Want a cheaper option?",
            )
        )
        replies.append(tr("حاجة أرخص", "Something cheaper"))
    elif concern in ("deadline", "trust"):
        chunks.append(
            tr(
                "تحب موظف يراجع النقطة دي معاك؟",
                "Would you like the team to check this?",
            )
        )
        replies.append(tr("كلّم موظف", "Human support"))
    elif not meta.get("unavailable"):
        chunks.append(tr(f"أضيف قطعة من {name} للسلة؟", f"Add one {name} to your bag?"))
        ctx["offer"] = {
            "sku": sku,
            "price": p["price"],
            "total": q["total"],
            "zone": zone,
            "cart": s["cart"],
            "currency": cfg.currency,
            "expires": now() + 900,
        }
        replies.extend([tr("أيوه ضيفها", "Yes please"), tr("مش دلوقتي", "Not now")])
        if not concern:
            stage = "decision"
    else:
        replies.append(tr("اختار ", "Select ") + name)
    return finish("\n".join(filter(None, chunks)), kind, stage, picks, replies)


def preview_add(c, s, cfg, cart, zone):
    grant = (s.get("quote") or {}).get("grant")
    if grant and cart.get(grant["sku"]) != s["cart"].get(grant["sku"]):
        grant = None
    return quote(c, cart, cfg, zone, grant)
