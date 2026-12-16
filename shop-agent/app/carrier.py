"""Read carrier rates and scan events through a merchant-configured HTTPS adapter."""

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from .chat import notify, session
from .commerce import quote, transition
from .db import log, now, one, orders, payments, sessions, uid


def call(cfg, action, body):
    if not cfg.carrier_url:
        raise HTTPException(404, "disabled")
    try:
        r = httpx.post(
            cfg.carrier_url.rstrip("/") + "/" + action,
            headers={"Authorization": "Bearer " + cfg.carrier_key},
            json=body,
            timeout=8,
        )
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            raise TypeError
        return data
    except (TypeError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(502, "shipping provider") from exc


def rate(db, cfg, key):
    with db.engine.connect() as c:
        s = session(c, key)
        q = s["quote"]
        if not q or (cfg.zones and not q.get("zone")):
            raise HTTPException(409, "zone")
    data = call(
        cfg,
        "rate",
        {
            "zone": q.get("zone", ""),
            "currency": q["currency"],
            "items": [{"sku": l["sku"], "quantity": l["qty"]} for l in q["lines"]],
        },
    )
    fee = data.get("fee")
    expiry = data.get("expires")
    if (
        type(fee) is not int
        or not 0 <= fee <= 10_000_000
        or data.get("currency") != q["currency"]
        or type(expiry) is not int
        or expiry < now() + 30
        or not isinstance(data.get("rate_id"), str)
        or not 1 <= len(data["rate_id"]) <= 100
    ):
        raise HTTPException(502, "invalid rate")
    with db.write() as c:
        s = session(c, key, True)
        if s["quote"] != q or one(
            c, select(payments.c.id).where(payments.c.id == q["id"])
        ):
            raise HTTPException(409, "changed")
        refreshed = quote(
            c,
            s["cart"],
            cfg,
            q.get("zone", ""),
            q.get("grant"),
            {"rate_id": data["rate_id"], "fee": fee, "expires": expiry},
        )
        refreshed.update(
            id=uid(),
            expires=min(
                expiry, now() + 900, (q.get("grant") or {}).get("expires", expiry)
            ),
        )
        from .db import reminders

        c.execute(
            reminders.update()
            .where(reminders.c.sid == s["id"], reminders.c.state == "scheduled")
            .values(quote_id=refreshed["id"])
        )
        s["context"].pop("offer", None)
        s["context"].pop("proposal", None)
        c.execute(
            sessions.update()
            .where(sessions.c.id == s["id"])
            .values(quote=refreshed, context=s["context"])
        )
        log(c, "shipping.rate", refreshed["id"], s["id"])
        return refreshed


def tracking(db, cfg, key, number):
    with db.engine.connect() as c:
        sid = session(c, key)["id"]
        order = one(
            c, select(orders).where(orders.c.sid == sid, orders.c.number == number)
        )
        if not order or not order["tracking"]:
            raise HTTPException(404, "tracking")
    data = call(
        cfg, "track", {"tracking": order["tracking"], "carrier": order["carrier"]}
    )
    if (
        data.get("tracking") != order["tracking"]
        or data.get("state") not in ("shipped", "delivered")
        or not isinstance(data.get("event", ""), str)
    ):
        raise HTTPException(502, "invalid scan")
    with db.write() as c:
        session(c, key, True)
        if order["state"] == "shipped" and data["state"] == "delivered":
            o, changed = transition(c, cfg, number, "delivered")
            if changed:
                notify(c, cfg, o)
        return {"state": data["state"], "event": data.get("event", "")[:300]}


def install(app, db, cfg, credential):
    @app.post("/api/shipping/rate")
    def fetch_rate(key=credential):
        return rate(db, cfg, key)

    @app.get("/api/orders/{number}/tracking")
    def track(number: str, key=credential):
        return tracking(db, cfg, key, number)

    @app.get("/api/payment-status")
    def payment_status(key=credential):
        with db.engine.connect() as c:
            sid = session(c, key)["id"]
            p = one(
                c,
                select(payments)
                .where(payments.c.sid == sid)
                .order_by(payments.c.created.desc())
                .limit(1),
            )
            if not p:
                return {}
            result = {
                "state": p["state"],
                "expires": p["quote"]["expires"],
                "amount": p["quote"]["total"],
                "currency": p["quote"]["currency"],
            }
            if p["state"] == "pending" and p["quote"]["expires"] > now():
                result["url"] = p["url"]
            return result
