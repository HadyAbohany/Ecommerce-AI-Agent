import hashlib
import secrets

from fastapi import HTTPException
from sqlalchemy import select

from .aftercare import payment_message
from .agent import answer, language, local_plan, planner
from .brand import book, greet, style
from .catalog import catalog
from .commerce import own_orders, status
from .customers import account
from .db import lessons, messages, now, one, outbox, rows, sessions, shop, tickets
from .offers import offers, suggest
from .personal import intent as personal_intent
from .personal import reply as personal_reply
from .providers import resolve
from .retention import preferences, recall, reminder_message, scheduled
from .retrieval import norm, semantic


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def session(c, token, lock=False):
    if not token:
        raise HTTPException(401, "session")
    q = select(sessions).where(
        sessions.c.token == digest(token), sessions.c.expires > now()
    )
    s = one(c, q.with_for_update() if lock else q)
    if not s:
        raise HTTPException(401, "session")
    return s


def open_session(c, lang, ticket=""):
    key = secrets.token_urlsafe(32)
    auth = {"token": digest(key), "expires": now() + 86400 * 14}
    if ticket:
        t = one(
            c,
            select(tickets)
            .where(
                tickets.c.id == digest(ticket),
                tickets.c.created > now() - 600,
                tickets.c.used.is_(False),
            )
            .with_for_update(),
        )
        if not t:
            raise HTTPException(401, "ticket")
        c.execute(tickets.update().where(tickets.c.id == t["id"]).values(used=True))
        c.execute(sessions.update().where(sessions.c.id == t["sid"]).values(**auth))
    else:
        c.execute(sessions.insert().values(channel="web", lang=lang, **auth))
    return key


def public_order(o):
    return {
        k: o[k] for k in ("number", "created", "state", "quote", "carrier", "tracking")
    }


def history(c, sid, after=0):
    items = rows(
        c,
        select(
            messages.c.seq,
            messages.c.created,
            messages.c.body,
            messages.c.role,
            messages.c.data,
        )
        .where(messages.c.sid == sid, messages.c.seq > after)
        .order_by(messages.c.seq.desc())
        .limit(80),
    )
    return items[::-1]


def snapshot(c, s, after=0):
    return {
        "customer_linked": account(c, s) is not None,
        "messages": history(c, s["id"], after),
        "orders": list(map(public_order, own_orders(c, s["id"]))),
        "quote": s["quote"],
        "cart": s["cart"],
        "human": s["human"],
        "lang": s["lang"],
        "preferences": preferences(c, s),
        "reminder": scheduled(c, s),
        "reminder_minutes": book(c)["rules"]["reminder_minutes"],
    }


def send(c, cfg, s, role, body, data=None, event=None):
    if role in ("store", "staff") and (
        s["context"].pop("offer", None) or s["context"].pop("proposal", None)
    ):
        c.execute(
            sessions.update()
            .where(sessions.c.id == s["id"])
            .values(context=s["context"])
        )
    c.execute(
        messages.insert().values(
            sid=s["id"], role=role, body=body, data=data or {}, event=event
        )
    )
    if role == "customer" or s["channel"] == "web" or s["last_in"] < now() - 86400:
        return
    payload = body
    if data and data.get("kind") in ("cart", "search", "compare", "stock"):
        key = secrets.token_urlsafe(24)
        c.execute(tickets.insert().values(id=digest(key), sid=s["id"]))
        payload = payload[:750] + (
            "\nالمتجر والسلة · رابط خاص لمدة ١٠ دقائق"
            if s["lang"] == "ar"
            else "\nYour private shop link · 10 minutes"
        )
        payload += f"\n{cfg.public_url}/#ticket={key}"
    c.execute(
        outbox.insert().values(
            target=s["channel"],
            payload={
                "to": s["sender"],
                "body": payload[:990],
                "until": s["last_in"] + 86400,
            },
        )
    )


def chat(db, cfg, token, text, event, peer=None):
    request = personal_intent(norm(text))

    def get(c, lock=False):
        if not peer:
            return session(c, token, lock)
        channel, sender = peer
        query = select(sessions).where(
            sessions.c.channel == channel, sessions.c.sender == sender
        )
        return one(c, query.with_for_update() if lock else query)

    def seen(c, s):
        return s and one(
            c,
            select(messages.c.seq).where(
                messages.c.sid == s["id"], messages.c.event == event
            ),
        )

    with db.engine.connect() as c:
        s = get(c)
        if seen(c, s):
            return
        initial_proposal = (s or {}).get("context", {}).get("proposal")
        initial_offer = (s or {}).get("context", {}).get("offer")
        settings = one(c, select(shop))
        tone = book(c)["rules"]["tone"]
        docs = settings["knowledge"]
        items = (
            catalog(c)
            if not request and resolve(cfg) and not (s and s["human"])
            else []
        )
    plan, engine = (
        (None, None)
        if s and s["human"]
        else (local_plan(text), "local")
        if request
        else planner(
            cfg,
            text,
            [d["title"][:120] for d in docs],
            s["context"] if s else {},
            items,
            docs,
            s["cart"] if s else {},
            tone,
        )
    )
    similarity = (
        semantic(cfg, text, docs)
        if not request and plan and plan.intent in ("policy", "unknown", "search")
        else []
    )
    with db.write() as c:
        s = get(c, True)
        if not s:
            c.execute(
                sessions.insert().values(
                    channel=peer[0], sender=peer[1], lang=language(text)
                )
            )
            s = get(c, True)
        if seen(c, s):
            return
        s.update(lang=language(text, s["lang"]), last_in=now())
        send(c, cfg, s, "customer", text, event=event)
        if not s["human"] and plan:
            if one(c, select(shop))["revision"] != settings["revision"]:
                similarity = []
                plan.reason = ""
                plan.topic = None
                plan.topics = []
                plan.skus = []
            if s["context"].get("offer") != initial_offer:
                s["context"].pop("offer", None)
            if s["context"].get("proposal") != initial_proposal:
                s["context"].pop("proposal", None)
            rules = book(c)["rules"]
            result = reminder_message(c, s, norm(text))
            if not result and request and plan.intent != "handoff":
                result = personal_reply(c, cfg, s, norm(text), request)
            if not result and plan.intent != "handoff":
                result = payment_message(c, cfg, s, norm(text))
            remembered = recall(c, s, norm(text)) if not result else None
            if isinstance(remembered, tuple):
                result = remembered
            if isinstance(remembered, list):
                plan.skus = remembered
                plan.intent = "search"
                plan.query = ""
            if (
                plan.intent in ("unknown", "policy", "clarify", "search", "stock")
                and not result
                and not remembered
            ):
                lesson = one(
                    c,
                    select(lessons).where(
                        lessons.c.state == "approved", lessons.c.question == norm(text)
                    ),
                )
                if lesson:
                    result = (
                        lesson["answer"],
                        {
                            "kind": "policy",
                            "source": "إجابة معتمدة · Approved answer",
                            "engine": "local",
                            "actions": ["read_approved_answer"],
                        },
                    )
            if result:
                s["context"].pop("offer", None)
                s["context"].pop("proposal", None)
            body, data = (
                result
                or offers(c, cfg, s, text, plan)
                or answer(c, cfg, s, text, plan, engine, similarity)
            )
            if isinstance(remembered, list):
                data.setdefault("actions", []).insert(0, "read_preferences")
            if data["kind"] == "greeting":
                body = greet(cfg, rules, s["lang"])
            elif not data.get("source"):
                body = style(body, s["lang"], rules)
            suggest(c, cfg, s, data, rules)
            if data.get("suggested"):
                extra = data["suggested"]
                if extra["mode"] == "extra":
                    body += (
                        (
                            "\nاقتراح إضافي. "
                            if s["lang"] == "ar"
                            else "\nOptional addition. "
                        )
                        + extra["why"]
                        + (
                            " اكتب «إيه اللي يكمله؟» للتفاصيل."
                            if s["lang"] == "ar"
                            else " Ask what goes with it for the price."
                        )
                    )
                elif s["context"].get("offer"):
                    head, _, question = body.rpartition("\n")
                    body = "\n".join([head, extra["why"], question])
            actions = data.setdefault("actions", [])
            if data["engine"] == "qwen-local":
                actions.insert(0, "interpret_need")
            if (
                cfg.carrier_url
                and data["kind"] in ("cart", "search", "policy")
                and "rate" not in (s.get("quote") or {})
            ):
                body += "\n" + (
                    "تكلفة الشحن تقديرية لحد ما تطلب تسعير شركة الشحن من السلة."
                    if s["lang"] == "ar"
                    else "Shipping is estimated until you retrieve a live rate in your bag."
                )
            if s["channel"] != "web" and len(body) > 750:
                s["context"].pop("proposal", None)
                s["context"].pop("offer", None)
            if not actions and data["kind"] == "cart":
                actions.extend(
                    ["set_cart", "review_cart"]
                    if plan.intent in ("remove", "quantity")
                    else ["review_cart"]
                )
            data["tools"] = plan.tools or actions
            if data["kind"] == "handoff":
                data["brief"] = {
                    k: v
                    for k, v in s["context"].items()
                    if k
                    in ("last", "uses", "required", "ceiling", "stage", "objection")
                }
                data["brief"]["cart"] = s["cart"]
                data["reason"] = s["context"].get(
                    "objection", s["context"].get("stage", "requested")
                )
            data.setdefault("stage", data["kind"])
            send(c, cfg, s, "assistant", body, data)
        elif not s["human"]:
            s["human"] = True
        c.execute(
            sessions.update()
            .where(sessions.c.id == s["id"])
            .values(
                lang=s["lang"],
                context=s["context"],
                human=s["human"],
                last_in=s["last_in"],
            )
        )


def notify(c, cfg, o):
    s = one(c, select(sessions).where(sessions.c.id == o["sid"]))
    send(c, cfg, s, "store", status(o, s["lang"]), {"kind": "status"})
