"""Independent, revocable preferences and one reminder per explicitly selected bag."""

import asyncio
import logging
import secrets

from fastapi import HTTPException
from sqlalchemy import select

from .brand import book
from .db import log, now, one, payments, profiles, reminders, rows, sessions
from .retrieval import norm, terms


def preferences(c, s):
    k = s["context"].get("profile_id")
    p = (
        one(c, select(profiles).where(profiles.c.id == k, profiles.c.expires > now()))
        if k
        else None
    )
    return {k: p[k] for k in ("size", "interests", "expires")} if p else None


def remember(c, s, data):
    from .chat import digest

    if data.action == "restore":
        k = digest(data.token)
        if not one(
            c,
            select(profiles.c.id).where(profiles.c.id == k, profiles.c.expires > now()),
        ):
            raise HTTPException(404, "profile expired")
        token = data.token
    else:
        old = s["context"].pop("profile_id", None)
        if old:
            c.execute(profiles.delete().where(profiles.c.id == old))
        token = None
        if data.action == "save":
            if not data.consent or not (data.size or data.interests):
                raise HTTPException(422, "consent")
            token = secrets.token_urlsafe(32)
            k = digest(token)
            c.execute(
                profiles.insert().values(
                    id=k,
                    size=data.size,
                    interests=data.interests,
                    expires=now() + 90 * 86400,
                )
            )
        else:
            for field in (
                "focus",
                "uses",
                "category",
                "last",
                "required",
                "exclude",
                "offer",
                "proposal",
                "ceiling",
                "pair",
            ):
                s["context"].pop(field, None)
    if token:
        s["context"]["profile_id"] = k
    c.execute(
        sessions.update().where(sessions.c.id == s["id"]).values(context=s["context"])
    )
    log(c, "memory." + data.action, s["id"], "customer")
    return {"token": token, "profile": preferences(c, s)}


def recall(c, s, t):
    from .catalog import catalog
    from .needs import tags

    profile = preferences(c, s)
    if not profile:
        return None
    ar = s["lang"] == "ar"
    if t in (
        "فاكر مقاسي",
        "مقاسي ايه",
        "فاكرني",
        "ايه اهتماماتي",
        "my size",
        "my preferences",
    ):
        return ("المقاس المحفوظ " if ar else "Saved size ") + (
            profile["size"] or "—"
        ) + (" · اهتماماتك " if ar else " · Interests ") + (
            profile["interests"] or "—"
        ), {"kind": "preferences", "engine": "local", "actions": ["read_preferences"]}
    if t in (
        "رشحلي علي ذوقي",
        "رشحلي منتج",
        "رشحلي",
        "رشحلي حاجه",
        "recommend something",
        "recommend an item",
        "رشحلي علي مقاسي",
        "ناسبني",
        "حسب اهتماماتي",
        "my recommendations",
        "recommend my size",
    ):
        items = catalog(c)
        interests = terms(profile["interests"])
        size = norm(profile["size"])
        picks = [
            p
            for p in items
            if p["stock"]
            and (not size or size in tags(p))
            and (not interests or tags(p) & interests)
        ]
        if not picks:
            return (
                "مش لاقي اختيار مطابق لتفضيلاتك. تحب تغيّرها؟"
                if ar
                else "No match for your saved preferences. Update them?"
            ), {
                "kind": "clarify",
                "engine": "local",
                "actions": ["read_preferences", "search_catalog"],
            }
        return [p["sku"] for p in picks[:3]]
    return None


def schedule(c, s, enabled):
    q = s["quote"]
    if not enabled:
        c.execute(
            reminders.update()
            .where(reminders.c.sid == s["id"], reminders.c.state == "scheduled")
            .values(state="cancelled")
        )
        return False
    if not q or not s["cart"]:
        raise HTTPException(409, "empty")
    existing = one(c, select(reminders).where(reminders.c.quote_id == q["id"]))
    if existing and existing["state"] == "sent":
        raise HTTPException(409, "already reminded")
    values = {
        "state": "scheduled",
        "due": now() + 60 * book(c)["rules"]["reminder_minutes"],
    }
    if existing:
        c.execute(
            reminders.update().where(reminders.c.id == existing["id"]).values(**values)
        )
    else:
        c.execute(reminders.insert().values(sid=s["id"], quote_id=q["id"], **values))
    log(c, "reminder.opt_in", s["id"], "customer")
    return True


def scheduled(c, s):
    return bool(
        c.scalar(
            select(reminders.c.id).where(
                reminders.c.sid == s["id"], reminders.c.state == "scheduled"
            )
        )
    )


def reminder_message(c, s, t):
    enable = t in (
        "فكرني بالسله",
        "فكرني بالسله بعدين",
        "فكرني بالطلب",
        "remind me about my cart",
        "remind me later",
    )
    disable = t in (
        "الغي التذكير",
        "متفكرنيش",
        "الغ التذكير",
        "stop reminders",
        "مش عايز تذكير",
        "stop",
    )
    if not (enable or disable):
        return None
    try:
        active = schedule(c, s, enable)
        mins = book(c)["rules"]["reminder_minutes"]
        ar = (
            f"هفكّرك هنا مرة واحدة بعد {mins} دقيقة لو السلة فضلت زي ما هي."
            if active
            else "وقفت تذكير السلة."
        )
        en = (
            f"One reminder here in {mins} minutes if the bag stays unchanged."
            if active
            else "Bag reminder cancelled."
        )
    except HTTPException:
        ar, en = (
            "التذكير محتاج سلة فيها منتجات ولسه ما بعتناش لها تذكير.",
            "You need a non-empty bag without a previous reminder.",
        )
    return (ar if s["lang"] == "ar" else en), {
        "kind": "reminder",
        "engine": "local",
        "actions": ["update_reminder"],
    }


def deliver_due(db, cfg):
    from .chat import send

    with db.write() as c:
        c.execute(profiles.delete().where(profiles.c.expires <= now()))
        for job in rows(
            c,
            select(reminders)
            .where(reminders.c.state == "scheduled", reminders.c.due <= now())
            .limit(100),
        ):
            s = one(
                c, select(sessions).where(sessions.c.id == job["sid"]).with_for_update()
            )
            q = s["quote"]
            ok = bool(
                q
                and q["id"] == job["quote_id"]
                and s["cart"]
                and not s["human"]
                and (s["channel"] != "web" or (s["expires"] or 0) > now())
                and not one(c, select(payments.c.id).where(payments.c.id == q["id"]))
            )
            if ok and s["last_in"] > job["due"] - 60:
                c.execute(
                    reminders.update()
                    .where(
                        reminders.c.id == job["id"], reminders.c.state == "scheduled"
                    )
                    .values(due=now() + 60 * book(c)["rules"]["reminder_minutes"])
                )
                continue
            changed = c.execute(
                reminders.update()
                .where(reminders.c.id == job["id"], reminders.c.state == "scheduled")
                .values(state="sent" if ok else "cancelled")
            )
            if ok and changed.rowcount:
                body = (
                    "زي ما طلبت، دي تذكرة بالسلة. حدّث السعر والتوفر قبل ما تكمّل."
                    if s["lang"] == "ar"
                    else "Your requested bag reminder. Refresh availability and prices before checkout."
                )
                send(c, cfg, s, "store", body, {"kind": "cart", "reminder": True})
                log(c, "reminder.sent", s["id"])


async def reminder_worker(db, cfg):
    while True:
        await asyncio.sleep(30)
        try:
            await asyncio.to_thread(deliver_due, db, cfg)
        except Exception:
            logging.getLogger(__name__).exception("Reminder worker failed")
