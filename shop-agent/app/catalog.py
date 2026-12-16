import csv
import io
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select

from .db import log, now, one, products, rows, shop


def safe_url(value):
    if not value:
        return ""
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username:
        raise ValueError("Only public HTTPS links are accepted")
    return value


def parse_csv(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if {"product_id", "product_name", "stock_quantity"} <= set(reader.fieldnames or ()):
        from .repository import products

        return products(reader)
    return validate_items(reader)


def validate_items(items):
    result = {}
    for i, item in enumerate(items, 2):
        try:
            sku = str(item["sku"]).strip().upper()
            price = Decimal(str(item["price"])) * 100
            stock = int(str(item["stock"]))
            if not re.fullmatch(r"[A-Z0-9_.-]{1,55}", sku) or sku in result:
                raise ValueError("invalid or duplicate SKU")
            if (
                not 0 < price <= 1_000_000_000
                or price != price.to_integral_value()
                or not 0 <= stock <= 10_000_000
            ):
                raise ValueError("price or stock")
            d = {
                k: str(item.get(k) or "").strip()
                for k in (
                    "ar",
                    "en",
                    "description_ar",
                    "description_en",
                    "art",
                    "image",
                    "tags",
                    "url",
                )
            }
            if (
                not (d["ar"] or d["en"])
                or max(len(d["ar"]), len(d["en"])) > 140
                or max(map(len, d.values())) > 1800
            ):
                raise ValueError("name or length")
            d["ar"] = d["ar"] or d["en"]
            d["en"] = d["en"] or d["ar"]
            safe_url(d["image"])
            safe_url(d["url"])
            result[sku] = {
                "sku": sku,
                "stock": stock,
                "price": int(price),
                "details": d,
                "active": True,
            }
        except (ValueError, KeyError, InvalidOperation, TypeError) as exc:
            raise ValueError(
                f"Check catalog row {i}, SKU, unique key, price, stock, link or name"
            ) from exc
    if not 1 <= len(result) <= 5000:
        raise ValueError("Supply 1–5000 products")
    return result


def validate_articles(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 500:
        raise ValueError("Supply 1–500 articles")
    docs = []
    for i, d in enumerate(items, 1):
        if not isinstance(d, dict) or not all(
            isinstance(d.get(k), str) and 0 < len(d[k].strip()) <= 2500
            for k in ("title", "tags", "ar", "en")
        ):
            raise ValueError(f"Article {i} needs title, tags, ar, en")
        entry = {k: d[k].strip() for k in ("title", "tags", "ar", "en")}
        if d.get("group") in (
            "faq",
            "shipping_policy",
            "warranty_policy",
            "return_policy",
        ):
            entry["group"] = d["group"]
        docs.append(entry)
    return docs


def revision(c, expected=None):
    settings = one(c, select(shop).with_for_update())
    if expected is not None and settings["revision"] != expected:
        raise HTTPException(409, "Catalog changed. Refresh before importing.")
    return settings["revision"]


def replace(c, items, source, expected=None):
    """A full snapshot replaces active items. Previous orders retain immutable line items."""
    rev = revision(c, expected)
    old = set(c.execute(select(products.c.sku)).scalars())
    c.execute(products.update().values(active=False))
    for sku in sorted(items):
        record = items[sku]
        stmt = (
            products.update().where(products.c.sku == sku)
            if sku in old
            else products.insert()
        )
        c.execute(stmt.values(**record))
    c.execute(shop.update().values(revision=rev + 1, updated=now(), source=source))
    log(c, "catalog", source, "staff", items=len(items), revision=rev + 1)


def catalog(c):
    items = rows(c, select(products).where(products.c.active).order_by(products.c.sku))

    def order(p):
        return (
            p["stock"] == 0,
            {"AIR": 0, "BUD": 1, "BEAT": 2, "PULSE": 3}.get(p["sku"], 4),
        )

    return [{**p.pop("details"), **p} for p in sorted(items, key=order)]


def money(n, cfg, lang):
    label = "ج.م" if lang == "ar" and cfg.currency == "EGP" else cfg.currency
    return f"{n // 100:,}" + (f".{n % 100:02d}" if n % 100 else "") + f" {label}"
