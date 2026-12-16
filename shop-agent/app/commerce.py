"""Authoritative cart, quote, fulfilment and customer-scoped access."""

import secrets

from fastapi import HTTPException
from sqlalchemy import select

from .brand import allowance
from .catalog import revision
from .db import (
    log,
    now,
    one,
    orders,
    outbox,
    payments,
    products,
    rows,
    sessions,
    shop,
    uid,
)

STATES = {
    "confirmed": ("تم التأكيد", "Confirmed"),
    "packing": ("قيد التجهيز", "Packing"),
    "shipped": ("خرج للشحن", "Shipped"),
    "delivered": ("تم التسليم", "Delivered"),
    "cancelled": ("ملغي", "Cancelled"),
}
NEXT = {
    "confirmed": ["packing", "cancelled"],
    "packing": ["shipped", "cancelled"],
    "shipped": ["delivered"],
}


def status(order, lang):
    name = STATES[order["state"]][lang == "en"]
    return " · ".join(
        filter(
            None, [order["number"], name, order.get("carrier"), order.get("tracking")]
        )
    )


def own_orders(c, sid):
    return rows(
        c,
        select(orders)
        .where(orders.c.sid == sid)
        .order_by(orders.c.created.desc())
        .limit(100),
    )


def delivery_fee(cfg, subtotal, zone=""):
    if zone and zone not in cfg.zones:
        raise HTTPException(422, "zone")
    fee = cfg.zones.get(zone, cfg.shipping)
    return 0 if cfg.free_at and subtotal >= cfg.free_at else fee


def quote(c, cart, cfg, zone="", grant=None, rate=None):
    if not cart:
        return None
    lines = []
    discount = 0
    for sku in sorted(cart):
        n = cart[sku]
        p = one(c, select(products).where(products.c.sku == sku, products.c.active))
        if not p or n > p["stock"] or not 1 <= n <= 50:
            raise HTTPException(409, "stock")
        discount += allowance(c, grant, p, n)
        lines.append(
            {
                "sku": sku,
                "qty": n,
                "ar": p["details"]["ar"],
                "en": p["details"]["en"],
                "price": p["price"],
                **{
                    k: p["details"][k]
                    for k in ("category", "subcategory", "brand")
                    if k in p["details"]
                },
            }
        )
    subtotal = sum(l["qty"] * l["price"] for l in lines)
    fee = delivery_fee(cfg, subtotal - discount, zone)
    if rate:
        if rate["expires"] <= now():
            raise HTTPException(409, "expired")
        fee = rate["fee"]
    return {
        "lines": lines,
        "subtotal": subtotal,
        "fee": fee,
        "total": subtotal + fee - discount,
        **({"discount": discount, "grant": grant} if discount else {}),
        "currency": cfg.currency,
        **({"rate": rate} if rate else {}),
        **({"zone": zone} if zone else {}),
    }


def set_cart(c, s, cfg, cart, grant=None):
    if one(
        c,
        select(payments.c.id).where(
            payments.c.sid == s["id"], payments.c.state.in_(["opening", "pending"])
        ),
    ):
        raise HTTPException(409, "payment pending")
    if len(cart) > 30:
        raise HTTPException(400, "limit")
    if cart and not grant and (s["quote"] or {}).get("grant"):
        old = s["quote"]["grant"]
        if old["expires"] > now() and cart.get(old["sku"]) == s["cart"].get(old["sku"]):
            grant = old
    try:
        q = quote(c, cart, cfg, s["context"].get("zone", ""), grant)
    except HTTPException as error:
        if error.detail != "discount expired":
            raise
        q = quote(c, cart, cfg, s["context"].get("zone", ""))
    from .db import reminders

    c.execute(
        reminders.update()
        .where(reminders.c.sid == s["id"], reminders.c.state == "scheduled")
        .values(state="cancelled")
    )
    s["context"].pop("proposal", None)
    if q:
        q.update(
            id=uid(),
            expires=min(
                now() + 900, (q.get("grant") or {}).get("expires", now() + 900)
            ),
        )
    s["context"].pop("offer", None)
    s.update(cart=cart, quote=q)
    c.execute(
        sessions.update()
        .where(sessions.c.id == s["id"])
        .values(cart=cart, quote=q, context=s["context"])
    )
    return q


def emit(c, cfg, o):
    log(c, "order." + o["state"], o["number"], o["sid"], total=o["quote"]["total"])
    if cfg.hook_url:
        payload = {
            k: o.get(k)
            for k in (
                "number",
                "created",
                "state",
                "quote",
                "tracking",
                "carrier",
                "delivery",
            )
        }
        c.execute(outbox.insert().values(target="orders", payload=payload))


def confirm(c, s, cfg, quote_id, address):
    previous = one(
        c, select(orders).where(orders.c.id == quote_id, orders.c.sid == s["id"])
    )
    if previous:
        return previous, False
    q = s["quote"]
    if not q or q["id"] != quote_id or q["expires"] <= now():
        raise HTTPException(409, "expired")
    if one(c, select(payments.c.id).where(payments.c.id == quote_id)):
        raise HTTPException(409, "payment pending")
    reserve(c, s, cfg, q)
    return record(c, s, cfg, q, address), True


def reserve(c, s, cfg, q):
    if cfg.zones and not q.get("zone"):
        raise HTTPException(409, "zone")
    if cfg.carrier_url and not q.get("rate"):
        raise HTTPException(409, "shipping rate required")
    revision(c)
    current = quote(c, s["cart"], cfg, q.get("zone", ""), q.get("grant"), q.get("rate"))
    if not current or any(q[k] != v for k, v in current.items()):
        raise HTTPException(409, "changed")
    for line in q["lines"]:
        n = line["qty"]
        changed = c.execute(
            products.update()
            .where(
                products.c.sku == line["sku"], products.c.active, products.c.stock >= n
            )
            .values(stock=products.c.stock - n)
        )
        if changed.rowcount != 1:
            raise HTTPException(409, "stock")
    c.execute(shop.update().values(revision=shop.c.revision + 1))


def record(c, s, cfg, q, address):
    o = {
        "id": q["id"],
        "sid": s["id"],
        "number": "NG-" + secrets.token_hex(5).upper(),
        "state": "confirmed",
        "quote": q,
        "delivery": address,
        "created": now(),
        "tracking": "",
        "carrier": "",
    }
    c.execute(orders.insert().values(**o))
    set_cart(c, s, cfg, {})
    emit(c, cfg, o)
    return o


def transition(c, cfg, number, state, sid=None, carrier="", tracking=""):
    stmt = select(orders).where(orders.c.number == number)
    if sid:
        stmt = stmt.where(orders.c.sid == sid)
    o = one(c, stmt.with_for_update())
    if not o:
        raise HTTPException(404, "missing")
    if state == o["state"]:
        return o, False
    if state not in NEXT.get(o["state"], []) or (
        sid and (state != "cancelled" or o["state"] != "confirmed")
    ):
        raise HTTPException(409, "state")
    if state == "shipped":
        if not carrier.strip() or not tracking.strip():
            raise HTTPException(422, "tracking")
        o.update(carrier=carrier, tracking=tracking)
    if state == "cancelled" and o["quote"].get("paid"):
        raise HTTPException(409, "paid order requires merchant refund")
    if state == "cancelled":
        revision(c)
        for line in o["quote"]["lines"]:
            c.execute(
                products.update()
                .where(products.c.sku == line["sku"])
                .values(stock=products.c.stock + line["qty"])
            )
        c.execute(shop.update().values(revision=shop.c.revision + 1))
        from .service import restocked

        restocked(c, cfg)
    o["state"] = state
    c.execute(
        orders.update()
        .where(orders.c.id == o["id"])
        .values(state=state, carrier=o["carrier"], tracking=o["tracking"])
    )
    emit(c, cfg, o)
    return o, True
