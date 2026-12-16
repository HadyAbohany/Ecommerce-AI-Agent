"""Opt-in stock notifications and human-reviewed exchanges."""

from fastapi import HTTPException
from sqlalchemy import select

from .db import audit, cases, log, now, one, orders, products, rows, sessions, watches


def watch(c, s, picks, t, finish, tr, tools):
    remove = any(
        x in t
        for x in (
            "الغي التنبيه",
            "الغ التنبيه",
            "stop alerts",
            "مش عايز تنبيه",
            "متبلغنيش",
            "بلاش تنبيه",
            "don t notify",
            "do not notify",
        )
    )
    sku = s["context"].get("waiting_for")
    if len(picks) == 1 and (
        not sku or not picks[0]["stock"] or picks[0]["sku"].lower() in t.split()
    ):
        sku = picks[0]["sku"]
    if remove:
        stmt = watches.delete().where(watches.c.sid == s["id"])
        c.execute(stmt.where(watches.c.sku == sku) if sku else stmt)
        tools.append("stop_alert")
        return finish(
            tr("أوقفت تنبيه المخزون.", "Stock alert disabled."), "watch", "support"
        )
    p = one(c, select(products).where(products.c.active, products.c.sku == sku))
    if not p or p["stock"]:
        return finish(
            tr(
                "اختار منتج غير متاح الأول عشان أفعّل التنبيه.",
                "Please select an out-of-stock item first.",
            ),
            "clarify",
            "discovery",
        )
    already = one(
        c, select(watches).where(watches.c.sku == sku, watches.c.sid == s["id"])
    )
    if not already:
        c.execute(watches.insert().values(sid=s["id"], sku=sku))
    tools.append("subscribe_stock")
    name = p["details"][s["lang"]]
    return finish(
        tr(
            f"هتلاقي تنبيه هنا لما {name} يتوفر. ده مش حجز.",
            "You'll see a message here when "
            + name
            + " is back. This doesn't reserve it.",
        ),
        "watch",
        "support",
        quick=[tr("الغي التنبيه", "Stop alerts")],
    )


def restocked(c, cfg):
    from .chat import send

    due = rows(
        c,
        select(watches.c.id, watches.c.sid, watches.c.sku, products.c.details)
        .join(products, products.c.sku == watches.c.sku)
        .where(products.c.active, products.c.stock > 0),
    )
    for a in due:
        if not c.execute(watches.delete().where(watches.c.id == a["id"])).rowcount:
            continue
        s = one(c, select(sessions).where(sessions.c.id == a["sid"]))
        name = a["details"][s["lang"]]
        send(
            c,
            cfg,
            s,
            "store",
            name
            + (
                " رجع للمخزون. راجع التوفر قبل الشراء."
                if s["lang"] == "ar"
                else " is back. Check availability before buying."
            ),
            {"kind": "stock", "skus": [a["sku"]]},
        )
    return len(due)


def exchange(c, s, number, sku, reason, photo):
    order = one(
        c,
        select(orders)
        .where(orders.c.sid == s["id"], orders.c.number == number)
        .with_for_update(),
    )
    if (
        not order
        or order["state"] != "delivered"
        or sku not in {x["sku"] for x in order["quote"]["lines"]}
    ):
        raise HTTPException(404, "delivered item")
    from .brand import book
    from .db import returns

    if one(
        c,
        select(returns.c.id).where(
            returns.c.number == number,
            returns.c.sku == sku,
            returns.c.state != "declined",
        ),
    ):
        raise HTTPException(409, "return active")
    old = one(c, select(cases).where(cases.c.number == number, cases.c.sku == sku))
    if old and old["state"] == "open":
        return old
    delivered = c.scalar(
        select(audit.c.created).where(
            audit.c.subject == number, audit.c.action == "order.delivered"
        )
    )
    if delivered is None:
        raise HTTPException(409, "delivery date")
    record = {
        "reason": reason,
        "photo": photo,
        "state": "open",
        "closed": None,
        "reply": "",
    }
    days = book(c)["rules"]["auto_exchange_days"]
    if not old and days and now() - delivered <= days * 86400:
        record.update(
            state="approved",
            closed=now(),
            reply="تم قبول طلب الاستبدال مبدئيًا. الفريق هيتابع التنفيذ."
            if s["lang"] == "ar"
            else "Exchange authorized for staff processing.",
        )
    if old:
        c.execute(
            cases.update()
            .where(cases.c.id == old["id"])
            .values(**record, reopened=old["reopened"] + 1)
        )
    else:
        c.execute(
            cases.insert().values(
                **record, sid=s["id"], delivered=delivered, number=number, sku=sku
            )
        )
    log(c, "exchange.open", number, s["id"], sku=sku)
    return one(c, select(cases).where(cases.c.number == number, cases.c.sku == sku))


def resolve_case(c, cfg, key, status, reply):
    from .chat import send

    case = one(c, select(cases).where(cases.c.id == key).with_for_update())
    if not case:
        raise HTTPException(404, "missing")
    if case["state"] != "open":
        raise HTTPException(409, "closed")
    c.execute(
        cases.update()
        .where(cases.c.id == key)
        .values(state=status, reply=reply, closed=now())
    )
    s = one(c, select(sessions).where(sessions.c.id == case["sid"]))
    send(
        c,
        cfg,
        s,
        "staff",
        case["number"] + " · " + case["sku"] + " · " + reply,
        {"kind": "status"},
    )
    log(c, "exchange." + status, key, "staff")
