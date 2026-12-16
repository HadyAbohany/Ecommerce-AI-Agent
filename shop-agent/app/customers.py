"""Customer archive and verified store-to-agent handoff, independent of fulfillment."""

import csv
import hashlib
import secrets
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy import distinct, func, select

from .db import (
    archive,
    customer_sessions,
    customers,
    log,
    orders,
    rows,
    sessions,
    tickets,
    uid,
)


def external_key(value):
    # Repository IDs are opaque references, never authentication credentials.
    if not value or not value.strip() or len(value) > 128:
        raise ValueError("Expected a non-empty external identifier")
    return hashlib.sha256(value.strip().encode()).hexdigest()


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def cents(amount):
    n = Decimal(amount) * 100
    if not n.is_finite() or not 0 <= n <= 100_000_000_000 or n != n.to_integral_value():
        raise ValueError("Invalid amount")
    return int(n)


def import_history(c, folder, currency):
    """One transaction. Retain no demographics, contact details or source session IDs."""
    users = folder / "users.csv"
    purchases = folder / "purchases.csv"
    if not users.exists() and not purchases.exists():
        return
    if not users.is_file() or not purchases.is_file():
        raise ValueError("Supply users.csv and purchases.csv together")
    profiles, records, receipts, seen = {}, [], {}, set()
    products = {
        r["product_id"].strip().upper(): r for r in csv_rows(folder / "products.csv")
    }
    for i, row in enumerate(csv_rows(users), 2):
        key = external_key(row.get("user_id"))
        category = (row.get("preferred_category") or "").strip()
        if key in profiles or len(category) > 120:
            raise ValueError(f"Check users.csv row {i}")
        profiles[key] = {"id": key, "category": category}
    if not profiles:
        raise ValueError("No customers found in users.csv")
    for i, row in enumerate(csv_rows(purchases), 2):
        try:
            key = external_key(row["user_id"])
            receipt = external_key(row["order_id"])
            purchase = external_key(row["purchase_id"])
            sku = (row["product_id"] or "").strip().upper()
            p = products[sku]
            qty = int(row["quantity"])
            price = cents(row["unit_price"])
            date = datetime.fromisoformat(row["order_date"])
            if date.tzinfo:
                date = date.astimezone(UTC).replace(tzinfo=None)
            if (
                key not in profiles
                or receipt in receipts
                and receipts[receipt] != key
                or purchase in seen
                or not 1 <= qty <= 100000
                or price * qty != cents(row["total_amount"])
            ):
                raise ValueError
            receipts[receipt] = key
            seen.add(purchase)
            records.append(
                {
                    "id": purchase,
                    "customer": key,
                    "receipt": receipt,
                    "purchased": date.isoformat(),
                    "currency": currency,
                    "item": {
                        "sku": sku,
                        "qty": qty,
                        "price": price,
                        "ar": p["product_name"],
                        "en": p["product_name"],
                        "category": p["category"],
                        "subcategory": p["subcategory"],
                        "brand": p["brand"],
                    },
                }
            )
        except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(
                f"Check purchases.csv row {i}, references, date, quantity or totals"
            ) from exc
    c.execute(customers.insert(), list(profiles.values()))
    if records:
        c.execute(archive.insert(), records)
    log(
        c,
        "archive.import",
        "repository",
        customers=len(profiles),
        orders=len(receipts),
        lines=len(records),
    )


def summary(c):
    return {
        "customers": c.scalar(select(func.count()).select_from(customers)),
        "buyers": c.scalar(select(func.count(distinct(archive.c.customer)))),
        "orders": c.scalar(select(func.count(distinct(archive.c.receipt)))),
        "lines": c.scalar(select(func.count()).select_from(archive)),
    }


def issue_ticket(c, user_id, sample, lang, actor="staff"):
    """Only the authorized store backend can request a fresh account session."""
    if sample:
        counts = (
            select(archive.c.customer, func.count().label("n"))
            .group_by(archive.c.customer)
            .subquery()
        )
        stmt = select(customers.c.id).outerjoin(
            counts, counts.c.customer == customers.c.id
        )
        if sample == "returning":
            stmt = stmt.where(counts.c.n > 0).order_by(counts.c.n.desc())
        else:
            stmt = stmt.where(counts.c.n.is_(None))
        key = c.scalar(stmt.order_by(customers.c.id).limit(1))
    else:
        key = c.scalar(
            select(customers.c.id).where(customers.c.id == external_key(user_id))
        )
    if not key:
        raise HTTPException(404, "customer not found")
    sid = uid()
    code = secrets.token_urlsafe(32)
    c.execute(sessions.insert().values(id=sid, channel="web", lang=lang))
    c.execute(customer_sessions.insert().values(sid=sid, customer=key))
    c.execute(tickets.insert().values(id=external_key(code), sid=sid))
    log(c, "customer.ticket", sid, actor)
    return {"ticket": code, "expires_in": 600}


def account(c, s):
    return (
        c.execute(
            select(customers)
            .join(customer_sessions, customer_sessions.c.customer == customers.c.id)
            .where(customer_sessions.c.sid == s["id"])
        )
        .mappings()
        .first()
    )


def receipts(c, customer):
    """Expose purchase lines only. No addresses or action tokens from other sessions."""
    groups = {}
    for r in rows(
        c,
        select(archive)
        .where(archive.c.customer == customer["id"])
        .order_by(archive.c.purchased.desc(), archive.c.id),
    ):
        group = groups.setdefault(
            r["receipt"],
            {
                "date": r["purchased"][:10],
                "currency": r["currency"],
                "lines": [],
                "source": "archive",
            },
        )
        group["lines"].append(r["item"])
    result = list(groups.values())
    # Include only confirmed or fulfilled orders from sessions of this same account.
    for r in rows(
        c,
        select(orders.c.created, orders.c.quote)
        .join(customer_sessions, orders.c.sid == customer_sessions.c.sid)
        .where(
            customer_sessions.c.customer == customer["id"],
            orders.c.state.in_(("confirmed", "packing", "shipped", "delivered")),
        )
        .order_by(orders.c.created.desc()),
    ):
        q = r["quote"]
        lines = []
        for line in q["lines"]:
            public = {
                k: line[k]
                for k in (
                    "sku",
                    "qty",
                    "ar",
                    "en",
                    "price",
                    "category",
                    "subcategory",
                    "brand",
                )
                if k in line
            }
            if (q.get("grant") or {}).get("sku") == line["sku"]:
                public["price"] -= q.get("discount", 0) // line["qty"]
            lines.append(public)
        result.append(
            {
                "date": datetime.fromtimestamp(r["created"], UTC).date().isoformat(),
                "currency": q["currency"],
                "source": "shop",
                "lines": lines,
            }
        )
    return sorted(result, key=lambda r: r["date"], reverse=True)
