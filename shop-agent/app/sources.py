"""Pull a reviewable snapshot into the native order system. No external write permissions needed."""

import os
import re
from html import unescape

import httpx

from .catalog import validate_items


def required(key):
    value = os.getenv(key)
    if not value:
        raise ValueError(f"Set {key}")
    return value


def https(name):
    url = required(name).rstrip("/")
    if not url.startswith("https://"):
        raise ValueError("HTTPS is required")
    return url


def generic(client, cfg):
    token = os.getenv("FEED_TOKEN")
    res = client.get(
        https("FEED_URL"), headers={"Authorization": f"Bearer {token}"} if token else {}
    )
    res.raise_for_status()
    data = res.json()
    if data["currency"] != cfg.currency:
        raise ValueError("Currency mismatch")
    return data["items"]


def woo(client, cfg):
    base = https("WOO_URL") + "/wp-json/wc/v3/products"
    auth = (required("WOO_KEY"), required("WOO_SECRET"))
    if required("WOO_CURRENCY") != cfg.currency:
        raise ValueError("Currency mismatch")

    def page(path, **params):
        for i in range(1, 52):
            response = client.get(
                path, auth=auth, params=dict(page=i, per_page=100, **params)
            )
            response.raise_for_status()
            batch = response.json()
            yield from batch
            if i >= int(response.headers.get("X-WP-TotalPages", 1)):
                return
        raise ValueError("Too many products")

    for product in page(base, status="publish"):
        if product["type"] not in ("simple", "variable"):
            raise ValueError("Only simple and variable products are supported")
        variants = (
            page(f"{base}/{product['id']}/variations", status="publish")
            if product["type"] == "variable"
            else [product]
        )
        for v in variants:
            label = (
                product["name"]
                + " "
                + " ".join(a.get("option", "") for a in v.get("attributes", []))
            )
            desc = unescape(
                re.sub("<[^>]+>", " ", product.get("short_description", ""))
            )[:1400]
            image = v.get("image") or next(iter(product.get("images", [])), {})
            yield {
                "sku": v.get("sku") or f"WC-{v['id']}",
                "ar": label,
                "en": label,
                "price": v["price"],
                "stock": v["stock_quantity"]
                if v.get("stock_status") == "instock"
                else 0,
                "image": image.get("src", ""),
                "url": product["permalink"],
                "description_ar": desc,
                "description_en": desc,
            }


def shopify(client, cfg):
    url = https("SHOPIFY_URL") + "/api/" + required("SHOPIFY_VERSION") + "/graphql.json"
    query = """query Products($cursor:String){ products(first:25,after:$cursor){
      pageInfo{hasNextPage endCursor} nodes{title onlineStoreUrl description
      variants(first:100){pageInfo{hasNextPage} nodes{id sku title quantityAvailable availableForSale image{url} price{amount currencyCode}}}}}}"""
    cursor = None
    for _ in range(200):
        r = client.post(
            url,
            json={"query": query, "variables": {"cursor": cursor}},
            headers={"X-Shopify-Storefront-Access-Token": required("SHOPIFY_TOKEN")},
        )
        r.raise_for_status()
        doc = r.json()
        if doc.get("errors"):
            raise ValueError("Check Shopify catalog and inventory scopes")
        page = doc["data"]["products"]
        for p in page["nodes"]:
            if p["variants"]["pageInfo"]["hasNextPage"]:
                raise ValueError("More than 100 variants. Use a complete CSV export.")
            for v in p["variants"]["nodes"]:
                if v["price"]["currencyCode"] != cfg.currency:
                    raise ValueError("Currency mismatch")
                name = p["title"] + (
                    " " + v["title"] if v["title"] != "Default Title" else ""
                )
                yield {
                    "sku": v["sku"] or "SH-" + v["id"].split("/")[-1],
                    "ar": name,
                    "en": name,
                    "price": v["price"]["amount"],
                    "stock": v["quantityAvailable"] if v["availableForSale"] else 0,
                    "image": (v.get("image") or {}).get("url", ""),
                    "url": p["onlineStoreUrl"] or "",
                    "description_ar": p["description"][:1400],
                    "description_en": p["description"][:1400],
                }
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]
    raise ValueError("Incomplete snapshot")


SOURCES = {"woo": woo, "shopify": shopify, "feed": generic}


def fetch(source, cfg):
    with httpx.Client(timeout=15) as client:
        return validate_items(SOURCES[source](client, cfg))
