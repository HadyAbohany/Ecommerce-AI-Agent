"""Signed merchant bridge. Local stock is held until a verified outcome or expiry."""

import asyncio
import hmac
import json
import logging
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from .catalog import revision
from .chat import notify, session
from .commerce import record, reserve
from .db import log, now, one, payments, products, rows, sessions, shop
from .service import restocked

ACTIVE = ("opening", "pending")


def sign(cfg, raw):
    return "sha256=" + hmac.digest(cfg.payment_secret.encode(), raw, "sha256").hex()


def checkout(db, cfg, key, data):
    if not cfg.payment_url:
        raise HTTPException(404, "disabled")
    with db.write() as c:
        s = session(c, key, True)
        q = s["quote"]
        if not q or data.quote != q["id"] or q["expires"] <= now() + 30:
            raise HTTPException(409, "expired")
        previous = one(
            c,
            select(payments).where(
                payments.c.id == data.quote, payments.c.sid == s["id"]
            ),
        )
        address = data.model_dump(include={"name", "phone", "address"})
        if previous:
            if previous["state"] not in ACTIVE or previous["delivery"] != address:
                raise HTTPException(409, "payment started")
            if previous["url"]:
                return {"url": previous["url"]}
        else:
            reserve(c, s, cfg, q)
            c.execute(
                payments.insert().values(
                    id=data.quote,
                    sid=s["id"],
                    quote=q,
                    delivery=address,
                    state="opening",
                    url="",
                )
            )
            log(c, "payment.hold", q["id"], s["id"])
    payload = {
        "id": q["id"],
        "expires": q["expires"],
        "amount": q["total"],
        "currency": q["currency"],
        "lines": [{"sku": x["sku"], "qty": x["qty"]} for x in q["lines"]],
        "callback": cfg.public_url + "/hooks/payment",
        "return_url": cfg.public_url + "/",
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    try:
        r = httpx.post(
            cfg.payment_url,
            content=raw,
            headers={
                "Content-Type": "application/json",
                "Idempotency-Key": q["id"],
                "X-Signature-256": sign(cfg, raw),
            },
            timeout=10,
        )
        r.raise_for_status()
        value = r.json()
        address = value["url"]
        u = urlsplit(address)
        if (
            value["id"] != data.quote
            or value.get("reserved") is not True
            or u.scheme != "https"
            or u.netloc != cfg.payment_host
            or len(address) > 2048
            or "\\" in address
        ):
            raise ValueError
    except (ValueError, TypeError, AttributeError, KeyError, httpx.HTTPError) as exc:
        # A timeout might have happened after reservation. Retry the same key only.
        raise HTTPException(502, "payment retry") from exc
    with db.write() as c:
        p = one(
            c, select(payments).where(payments.c.id == data.quote).with_for_update()
        )
        if p["state"] not in ACTIVE or now() >= q["expires"]:
            raise HTTPException(409, "expired")
        if p["url"]:
            return {"url": p["url"]}
        c.execute(
            payments.update()
            .where(payments.c.id == data.quote)
            .values(url=address, state="pending")
        )
    return {"url": address}


def release(c, cfg, p, s, state):
    revision(c)
    for l in p["quote"]["lines"]:
        c.execute(
            products.update()
            .where(products.c.sku == l["sku"])
            .values(stock=products.c.stock + l["qty"])
        )
    c.execute(shop.update().values(revision=shop.c.revision + 1))
    c.execute(
        payments.update().where(payments.c.id == p["id"]).values(state=state, url="")
    )
    c.execute(
        sessions.update().where(sessions.c.id == s["id"]).values(quote=None, cart={})
    )
    log(c, "payment." + state, p["id"], p["sid"])
    restocked(c, cfg)


def reconcile(c, cfg, raw, sig):
    if not cfg.payment_url or not hmac.compare_digest(
        sign(cfg, raw).encode(), sig.encode()
    ):
        raise HTTPException(403, "signature")
    try:
        data = json.loads(raw)
        ref = data["reference"]
        if (
            data["state"] not in ("paid", "failed")
            or not isinstance(ref, str)
            or not 1 <= len(ref) <= 128
            or not isinstance(data["id"], str)
        ):
            raise ValueError
        if type(data["amount"]) is not int or not isinstance(data["currency"], str):
            raise ValueError
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(422, "event") from exc
    p = one(c, select(payments).where(payments.c.id == data["id"]).with_for_update())
    if not p:
        raise HTTPException(404, "payment")
    q = p["quote"]
    if data["currency"] != q["currency"] or data["amount"] != q["total"]:
        raise HTTPException(409, "amount")
    if p["state"] == "paid":
        if p["reference"] != ref or data["state"] != "paid":
            raise HTTPException(409, "conflict")
        return "paid"
    if p["state"] not in ACTIVE:
        if data["state"] == "paid":
            c.execute(
                payments.update().where(payments.c.id == p["id"]).values(state="review")
            )
            log(c, "payment.review", p["id"], reference=ref)
            return "review"
        return p["state"]
    s = one(c, select(sessions).where(sessions.c.id == p["sid"]).with_for_update())
    if data["state"] == "failed":
        release(c, cfg, p, s, "failed")
        return "failed"
    if now() >= q["expires"] or one(
        c, select(payments).where(payments.c.reference == ref)
    ):
        release(c, cfg, p, s, "review")
        log(c, "payment.review", p["id"], reference=ref)
        return "review"
    c.execute(
        payments.update()
        .where(payments.c.id == p["id"])
        .values(state="paid", reference=ref, url="")
    )
    order = record(c, s, cfg, {**q, "paid": True}, p["delivery"])
    notify(c, cfg, order)
    return "paid"


def expire(db, cfg):
    with db.write() as c:
        for p in rows(
            c,
            select(payments)
            .where(payments.c.state.in_(ACTIVE))
            .with_for_update(skip_locked=True),
        ):
            if p["quote"]["expires"] <= now():
                s = one(
                    c,
                    select(sessions).where(sessions.c.id == p["sid"]).with_for_update(),
                )
                release(c, cfg, p, s, "expired")


async def sweeper(db, cfg):
    while True:
        try:
            await asyncio.to_thread(expire, db, cfg)
        except Exception:
            logging.getLogger(__name__).exception("Reservation expiry failed")
        await asyncio.sleep(15)
