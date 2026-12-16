"""Order-scoped return intake, reverse logistics and refund reconciliation."""

from fastapi import HTTPException
from sqlalchemy import select

from .brand import book
from .db import audit, cases, log, now, one, orders, returns, sessions

NEXT = {
    "open": {"authorized", "declined"},
    "authorized": {"received", "declined"},
    "received": {"refund_pending", "declined"},
    "refund_pending": {"refunded"},
}


def intake(c, s, number, data):
    o = one(
        c,
        select(orders)
        .where(orders.c.sid == s["id"], orders.c.number == number)
        .with_for_update(),
    )
    if not o or o["state"] != "delivered":
        raise HTTPException(404, "order")
    line = next((x for x in o["quote"]["lines"] if x["sku"] == data.sku), None)
    if not line or data.qty > line["qty"]:
        raise HTTPException(422, "quantity")
    old = one(
        c, select(returns).where(returns.c.number == number, returns.c.sku == data.sku)
    )
    if old:
        return old
    if one(
        c,
        select(cases.c.id).where(
            cases.c.number == number,
            cases.c.sku == data.sku,
            cases.c.state != "declined",
        ),
    ):
        raise HTTPException(409, "exchange active")
    delivered = c.scalar(
        select(audit.c.created).where(
            audit.c.action == "order.delivered", audit.c.subject == number
        )
    )
    if delivered is None:
        raise HTTPException(409, "delivery")
    days = book(c)["rules"]["auto_return_days"]
    eligible = days and now() - delivered <= days * 86400 and data.unused
    grant = o["quote"].get("grant", {})
    amount = (
        line["price"] - (grant["per_unit"] if grant.get("sku") == data.sku else 0)
    ) * data.qty
    values = {
        "number": number,
        "sku": data.sku,
        "qty": data.qty,
        "sid": s["id"],
        "reason": data.reason,
        "state": "authorized" if eligible else "open",
        "delivered": delivered,
        "reference": "",
        "reply": "",
        "amount": amount,
    }
    key = c.execute(returns.insert().values(**values)).inserted_primary_key[0]
    log(c, "return." + values["state"], key, s["id"])
    return {**values, "id": key}


def change(c, cfg, key, data):
    from .chat import send

    record = one(c, select(returns).where(returns.c.id == key).with_for_update())
    if not record:
        raise HTTPException(404, "return")
    if data.state == record["state"]:
        return record
    if data.state not in NEXT.get(record["state"], set()):
        raise HTTPException(409, "state")
    if data.state == "refunded" and not data.reference:
        raise HTTPException(422, "refund reference")
    c.execute(
        returns.update()
        .where(returns.c.id == key)
        .values(state=data.state, reference=data.reference, reply=data.reply)
    )
    s = one(c, select(sessions).where(sessions.c.id == record["sid"]))
    send(
        c,
        cfg,
        s,
        "store",
        record["number"] + " · " + record["sku"] + " · " + data.reply,
        {"kind": "status"},
    )
    log(c, "return." + data.state, key, "staff")
    return {**record, "state": data.state}


def payment_message(c, cfg, s, t):
    from .db import payments

    if not any(
        x in t
        for x in (
            "حاله الدفع",
            "الدفع وصل",
            "دفعت",
            "المبلغ اتخصم",
            "payment status",
            "payment received",
            "لينك الدفع",
            "رابط دفع",
            "رابط الدفع",
            "payment link",
            "pay online",
        )
    ):
        return
    ar = s["lang"] == "ar"
    p = one(
        c,
        select(payments.c.state)
        .where(payments.c.sid == s["id"])
        .order_by(payments.c.created.desc())
        .limit(1),
    )
    status = {
        "paid": (
            "تم تحصيل آخر عملية دفع إلكتروني.",
            "Your last online payment was received.",
        ),
        "pending": (
            "مستنيين تأكيد البوابة. افتح طلباتي لو محتاج تكمل الدفع.",
            "Waiting for the gateway. Open My orders to resume.",
        ),
        "opening": (
            "جاري تجهيز عملية الدفع. راجع طلباتي.",
            "Payment is being prepared. Check My orders.",
        ),
        "failed": ("عملية الدفع الأخيرة فشلت.", "Last payment failed."),
        "expired": ("انتهت صلاحية عملية الدفع الأخيرة.", "Last checkout expired."),
        "review": (
            "العملية محتاجة مراجعة الفريق. متدفعش تاني.",
            "Contact support to verify this payment before retrying.",
        ),
    }
    link = any(k in t for k in ("لينك", "رابط", "payment link", "pay online"))
    if p and (not link or p["state"] in ("pending", "opening", "review")):
        return status[p["state"]][not ar], {
            "engine": "local",
            "kind": "status",
            "actions": ["review_payment"],
        }
    if not cfg.payment_url:
        return (
            "الدفع الإلكتروني مش مفعّل في المتجر ده."
            if ar
            else "Online payment is not enabled."
        ), {"engine": "local", "kind": "policy", "actions": ["payment_methods"]}
    if not link:
        return (
            "مفيش عملية دفع إلكتروني مسجلة في الجلسة دي."
            if ar
            else "No online payment in this session."
        ), {"engine": "local", "kind": "status", "actions": ["review_payment"]}
    if not s["cart"]:
        return (
            "اختار المنتج الأول. هتلاقي الدفع الإلكتروني بعد مراجعة السلة."
            if ar
            else "Choose an item first. Online payment follows bag review."
        ), {"engine": "local", "kind": "clarify", "actions": ["review_cart"]}
    return (
        "راجع السلة وبيانات التوصيل، وبعدين اختار الدفع الإلكتروني عشان نفتح صفحة الدفع."
        if ar
        else "Review your bag and delivery details, then choose online payment."
    ), {
        "engine": "local",
        "kind": "cart",
        "actions": ["review_cart", "payment_methods"],
    }
