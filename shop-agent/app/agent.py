"""Untrusted model output can only propose a query. Purchase writes are separate commands."""

import re
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from .catalog import money
from .commerce import delivery_fee, own_orders, set_cart, status
from .db import log, one, shop
from .needs import YES, paused, shopping_numbers
from .providers import resolve, run
from .retrieval import norm, terms
from .sales import RETURNS, articles, consult
from .search import ranked


def language(text, fallback="ar"):
    if re.search("[ء-ي]", text):
        return "ar"
    return "en" if re.search("[a-zA-Z]{2}", text) else fallback


class Plan(BaseModel):
    intent: Literal[
        "policy",
        "search",
        "compare",
        "stock",
        "add",
        "remove",
        "quantity",
        "status",
        "handoff",
        "greet",
        "cart",
        "unknown",
        "clarify",
    ] = "unknown"
    skus: list[str] = Field(default_factory=list, max_length=3)
    purpose: str = ""
    reason: str = Field(default="", max_length=320)
    question: str = Field(default="", max_length=220)
    tools: list[str] = Field(default_factory=list)
    query: str = Field(default="", max_length=180)
    topics: list[int] = Field(default_factory=list, max_length=5)
    objection: Literal[
        "", "price", "discount", "competitor", "trust", "deadline", "hesitation"
    ] = ""
    ceiling: int | None = Field(default=None, gt=0, le=10000000)
    quantity: int = Field(default=1, ge=1, le=50)
    topic: int | None = Field(default=None, ge=0)
    index: int | None = Field(default=None, ge=0, le=4)


def local_plan(text):
    t = norm(text)
    words = terms(t)

    def has(options):
        return bool(words.intersection(norm(options).split()))

    slot, numbers, qty, ceiling = shopping_numbers(t)
    intent = "unknown"
    if (
        has(
            "موظف موظفة موظفين انسان بشري موظفكم الدعم support human agent person representative"
        )
        or has("لموظف لموظفه")
        or any(
            phrase in t
            for phrase in ("اكلم حد", "خدمه العملاء", "حد من الفريق", "بني ادم")
        )
    ):
        intent = "handoff"
    elif has("شيل شيلها شيله احذف احذفها امسح امسحها remove delete") and not has(
        "مش متشيلش ماتشيلش not never"
    ):
        intent = "remove"
    elif (
        has("خليها خليهم خليه رجعها غير عدل change set")
        and (
            has(
                "كمية الكميه اتنين قطعتين قطعه قطع واحد واحده تلاته quantity two one three"
            )
            or re.search(r"\b(?:خليها|خليهم|خليه|رجعها|عدل) (?:ل *)?\d+\b", t)
        )
        and not has("مش متغيرش not never")
    ):
        intent = "quantity"
    elif has("الغي الغاء ارجع ابدل cancel return exchange refund") and not has(
        "ضيفها اضف ضيف ضيفلي add"
    ):
        intent = "policy"
    elif (
        has("طلبي اوردري طلبياتي طلباتي تتبع tracking track orders")
        or "حاله الطلب" in t
        or "فين الاوردر" in t
        or "my order" in t
        or re.search(r"ng [0-9a-f]{10}", t)
    ):
        intent = "status"
    elif has("قارن قارنهم قارني مقارنة فرق compare difference vs"):
        intent = "compare"
    elif has(
        "اضف زود حطها ضيفها ضيفه اضيف ضيف ضيفلي حط حطلي اشتري اطلب احجز add buy purchase"
    ):
        intent = "add"
    elif has("السلة سلة سلتي عربه المجموع هحاسب ادفعلك cart bag basket checkout"):
        intent = "cart"
    elif has(
        "متاح متاحه متوفر موجود موجوده مخزون متوفره فاضل stock available availability"
    ):
        intent = "stock"
    elif t in (
        "اهلا",
        "ايه اخبارك",
        "شكرا ليك",
        "صباح الخير",
        "مساء الخير",
        "اهلا بيك",
        "مرحبا",
        "هاي",
        "ازيك",
        "السلام عليكم",
        "hi",
        "hey",
        "hello",
        "hello there",
        "شكرا",
        "thanks",
    ):
        intent = "greet"
    elif has(
        "رشحلي رشح عايز عاوز محتاج اقترح منتجات منتجاتكم اعرض ارخص اغلي اسعار كتالوج وريني سعر ميزانيه recommend suggest catalog products show price under budget cheaper cheapest browse"
    ):
        intent = "search"
    # Do not use search terms here. They deliberately drop conditional words.
    if intent in ("add", "quantity", "remove") and (
        set(t.split())
        & {
            "لو",
            "بشرط",
            "شرط",
            "استني",
            "استنوا",
            "استنا",
            "اوعي",
            "هقولك",
            "او",
            "ولا",
            "or",
            "unless",
            "provided",
            "wait",
            "ولو",
            "اذا",
            "هل",
            "ينفع",
            "افترض",
            "فرضا",
            "مش",
            "لا",
            "بلاش",
            "ما",
            "متضيفش",
            "ماتضيفش",
            "if",
            "never",
            "not",
            "can",
            "could",
            "would",
        }
        or any(
            marker in t
            for marker in ("don t", "do not", "ماتحطش", "غيرت رايي", "بس لو", "only if")
        )
        or "?" in text
        or "؟" in text
    ):
        intent = "search" if intent == "add" else "cart"
    if intent == "add" and any(n == 0 or n > 50 for n in numbers):
        intent = "search"
    index = next(
        (
            i
            for i, opts in enumerate(
                [
                    "الاول الاولي اول اولى first",
                    "ثاني التاني الثانية التانية تاني second",
                    "التالت ثالث third",
                    "الرابع fourth",
                ]
            )
            if has(opts)
        ),
        None,
    )
    if index == 1 and not has("التاني الثانية التانية ثاني second"):
        index = None
    if slot is not None:
        index = slot
    if intent == "quantity" and (
        not numbers
        and not has("واحده واحد قطعه اتنين قطعتين اثنين تلاته ثلاثه one two three")
        or any(n < 1 or n > 50 for n in numbers)
    ):
        intent = "cart"
    if has(
        "توصيل هتوصلي هيوصلي توصلني توصلوني توصلوا بتوصلوا بيتشحن هتوصل الشحن مصاريف"
    ):
        t += " توصيل shipping"
    return Plan(
        intent=intent,
        query=t[:180],
        quantity=qty,
        index=index,
        ceiling=ceiling if ceiling and ceiling <= 10000000 else None,
    )


def planner(cfg, text, topics, context, items=(), docs=(), cart=None, tone="friendly"):
    """The model reads a snapshot. It gets no write tools, identities or delivery data."""
    basic = local_plan(text)
    provider = resolve(cfg)
    if (
        norm(text) in YES
        or paused(norm(text))
        or basic.intent
        in (
            "handoff",
            "status",
            "cart",
            "greet",
            "remove",
            "quantity",
            "add",
        )
    ):
        return basic, "local"

    if not provider:
        if (
            not cfg.local_dialogue
            or basic.intent not in ("unknown", "search")
            or basic.index is not None
        ):
            return basic, "local"
        from .brand import request_kind
        from .dialogue import interpret
        from .needs import USE_WORDS, objection

        if (
            objection(norm(text))
            or request_kind(norm(text))
            or terms(text)
            & terms(
                "بلغني فكرني نبهني التذكير التنبيه مقاسي ذوقي اقبل العرض ضمان الشحن استرجاع خصم preferences offer notify remind delivery warranty return"
            )
        ):
            return basic, "local"
        inferred = interpret(cfg, text, context, tone)
        if not inferred:
            return basic, "fallback"
        purpose = inferred.get("use")
        if isinstance(purpose, str) and not terms(text) & USE_WORDS:
            basic.purpose = {
                "calls": "مكالمات",
                "gym": "جيم",
                "travel": "سفر",
                "study": "مذاكره",
                "noise": "عزل",
            }.get(purpose, "")
        if context.get("last") and inferred.get("concern") in (
            "price",
            "trust",
            "hesitation",
            "deadline",
        ):
            basic.objection = inferred["concern"]
        return basic, "qwen-local"

    def execute(name, args):
        if name == "search_catalog":
            words = terms(str(args.get("query", ""))[:180])
            products = ranked(items, words) if words else list(items)
            cap = basic.ceiling or args.get("ceiling")
            return [
                {
                    "sku": p["sku"],
                    "ar": p["ar"],
                    "en": p["en"],
                    "price": p["price"] / 100,
                    "available": bool(p["stock"]),
                    "features": [p["description_ar"][:300], p["description_en"][:300]],
                }
                for p in products
                if not cap or p["price"] <= int(cap) * 100
            ][:8]
        if name == "read_policy":
            i = args.get("topic")
            if isinstance(i, int) and 0 <= i < len(docs):
                return docs[i]
            return {}
        if name == "preview_total":
            sku = args.get("sku")
            qty = int(args.get("quantity", 1))
            picks = dict(cart or {}) if args.get("include_cart") is True else {}
            if sku:
                picks[sku] = picks.get(sku, 0) + qty
            available = {p["sku"]: p for p in items}
            if (
                not picks
                or qty < 1
                or any(
                    k not in available or not 1 <= n <= min(50, available[k]["stock"])
                    for k, n in picks.items()
                )
            ):
                return {"available": False}
            subtotal = sum(available[k]["price"] * n for k, n in picks.items())
            fee = delivery_fee(cfg, subtotal, context.get("zone", ""))
            return {
                "subtotal": subtotal / 100,
                "shipping": fee / 100,
                "total": (subtotal + fee) / 100,
                "currency": cfg.currency,
            }
        return cart or {}

    try:
        recent = {
            k: v
            for k, v in context.items()
            if k
            in (
                "last",
                "category",
                "focus",
                "required",
                "ceiling",
                "uses",
                "objection",
                "stage",
                "rejected",
                "asking",
                "inclusive",
            )
        }
        recent["brand_tone"] = tone
        args, trace = run(provider, text, recent, topics, cfg.currency, execute)
        plan = Plan.model_validate(args)
        plan.tools = trace
        plan.purpose = ""
        if plan.intent in ("add", "remove", "quantity"):
            plan.intent = "search"
        if basic.index is not None:
            plan.index = basic.index
        plan.ceiling = basic.ceiling
        if basic.intent == "compare":
            plan.intent = "compare"
        if plan.intent == "handoff" and basic.intent != "handoff":
            plan.intent = "unknown"
        return plan, provider.name
    except (
        httpx.HTTPError,
        KeyError,
        ValueError,
        ValidationError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
    ):
        return basic, "fallback"


def answer(c, cfg, s, text, plan, engine, similarity):
    ar = s["lang"] == "ar"
    offer = s["context"].pop("offer", None)

    def tr(a, b):
        return a if ar else b

    def result(body, kind, **data):
        return body, dict(kind=kind, engine=engine, **data)

    if plan.intent == "handoff":
        s["human"] = True
        log(c, "handoff", s["id"], "customer")
        return result(
            tr(
                "حوّلت المحادثة للفريق. اكتب تفاصيل سؤالك هنا والموظف هيتابع معاك.",
                "I’ve passed this chat to our team. Leave the details here.",
            ),
            "handoff",
        )
    if paused(norm(text)):
        s["context"]["stage"] = "paused"
        return result(
            tr(
                "براحتك، مفيش أي تغيير في السلة. أنا هنا وقت ما تحتاجني.",
                "Take your time. Your bag is unchanged. I’m here if you need me.",
            ),
            "paused",
            stage="paused",
        )
    if plan.intent == "greet":
        return result(
            tr(
                "أهلًا بيك! بتدور على إيه النهارده؟",
                "Welcome! What are you shopping for today?",
            ),
            "greeting",
        )
    if plan.intent == "status":
        orders = own_orders(c, s["id"])
        ref = re.search(r"NG-[A-F0-9]{10}", text.upper())
        if ref:
            orders = [o for o in orders if o["number"] == ref[0]]
        if not orders:
            return result(
                tr(
                    "مفيش طلب مطابق في الجلسة دي. افتح المحادثة اللي اشتريت منها أو اطلب موظف.",
                    "No matching orders in this session. Use the original conversation or ask our team.",
                ),
                "status",
            )
        return result("\n".join(status(o, s["lang"]) for o in orders[:5]), "status")
    if s["cart"] and (
        norm(text)
        in (
            "اجمالي",
            "الاجمالي",
            "كام الاجمالي",
            "الاجمالي كام",
            "how much",
            "total",
            "total cost",
            "بكام",
            "هحاسب كام",
        )
        or any(
            x in norm(text)
            for x in (
                "اكد الطلب",
                "اكد الاوردر",
                "خلص الطلب",
                "confirm order",
                "confirm the order",
                "place order",
                "عايز اكمل الطلب",
            )
        )
    ):
        plan.intent = "cart"
    if plan.intent in ("cart", "remove", "quantity") and not (
        plan.intent == "cart"
        and terms(text) & terms("الشحن ضمان ارجع استرجاع warranty shipping return")
    ):
        q = s.get("quote")
        if q and plan.intent == "cart":
            from .commerce import quote
            from .db import now

            try:
                current = quote(
                    c,
                    s["cart"],
                    cfg,
                    s["context"].get("zone", ""),
                    q.get("grant"),
                    q.get("rate"),
                )
                if q["expires"] <= now() or any(
                    q.get(k) != v for k, v in current.items()
                ):
                    return result(
                        tr(
                            "سعر السلة أو صلاحية الملخص اتغيّروا. حدّث السعر من السلة.",
                            "Your quote expired or changed. Refresh it in your bag.",
                        ),
                        "cart",
                    )
            except HTTPException:
                return result(
                    tr(
                        "التوفر اتغيّر. راجع كميات السلة.",
                        "Availability changed. Review your bag quantities.",
                    ),
                    "cart",
                )
        if q and plan.intent != "cart":
            candidates = [
                l
                for l in q["lines"]
                if norm(l["ar"]) in norm(text)
                or norm(l["en"]) in norm(text)
                or l["sku"].lower() in terms(text)
            ]
            if plan.index is not None:
                candidates = q["lines"][plan.index : plan.index + 1]
            if len(q["lines"]) == 1 and not candidates and plan.index is None:
                relevant = terms(text) - terms(
                    "شيلها شيله شيل امسح احذف امسحها احذفها رجعها ل المنتج ده دا السلة من سله السلعه اخر قطعه واحده واحد اتنين قطعتين تلاته ثلاثه خليه خليها خليهم الكميه عدل غير remove delete this item that cart bag one two three set quantity change please it"
                )
                if not any(not w.isdigit() for w in relevant):
                    candidates = q["lines"]
            if len(candidates) != 1:
                return result(
                    tr(
                        "تقصد أنهي منتج من السلة؟ اكتب اسمه كامل.",
                        "Which item in your bag? Use its full name.",
                    ),
                    "cart",
                )
            selected = candidates[0]
            cart = s["cart"].copy()
            if plan.intent == "remove":
                del cart[selected["sku"]]
            else:
                cart[selected["sku"]] = plan.quantity
            try:
                q = set_cart(c, s, cfg, cart)
            except HTTPException:
                return result(
                    tr(
                        "الكمية مش متاحة. السلة زي ما هي.",
                        "Quantity unavailable. Your bag is unchanged.",
                    ),
                    "cart",
                )
        if q:
            items = " · ".join(l[s["lang"]] + " × " + str(l["qty"]) for l in q["lines"])
            return result(
                items
                + "\n"
                + tr("الإجمالي بالشحن ", "Total including shipping ")
                + money(q["total"], cfg, s["lang"])
                + tr(
                    ". راجع السلة وأكّد بيانات التوصيل عشان الطلب يتسجّل.",
                    ". Review your bag and confirm your details to place the order.",
                ),
                "cart",
            )
        return result(tr("السلة فاضية حاليًا.", "Your bag is empty."), "cart")
    # Only a complete imperative before the conjunction can edit a bag.
    pair = re.split(
        r"\s+(?:وقولي|وقوللي|وعرفني|and tell me|and show me)\s+",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(pair) == 2 and plan.intent == "add":
        first = local_plan(pair[0])
        second = local_plan(pair[1])
        if first.intent == "add" and second.intent not in (
            "add",
            "quantity",
            "remove",
            "handoff",
        ):
            body, data = consult(c, cfg, s, pair[0], first, engine, [], offer)
            if data["kind"] == "cart":
                docs = one(c, select(shop))["knowledge"]
                for doc in articles(docs, terms(second.query), second, [], ""):
                    body += "\n" + doc[s["lang"]]
                    data["actions"].append("read_policy")
                    data.setdefault("sources", []).append(doc["title"])
                if data.get("sources"):
                    data["source"] = " · ".join(data["sources"])
            return body, data
    body, data = consult(c, cfg, s, text, plan, engine, similarity, offer)
    if data["kind"] == "policy" and terms(text) & RETURNS:
        data["actions"].append("review_orders")
        if any(o["state"] == "delivered" for o in own_orders(c, s["id"])):
            body += tr(
                "\nتقدر تفتح طلب استرجاع أو استبدال من «طلباتي» وتختار الصنف اللي استلمته.",
                "\nOpen My orders and select the delivered item to request a return or exchange.",
            )
            data["show_orders"] = True
    return body, data
