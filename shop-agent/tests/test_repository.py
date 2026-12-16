import csv
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.catalog import catalog, parse_csv
from app.chat import chat, history, open_session, session
from app.config import ROOT, repository_folder
from app.db import Database, orders, products, sessions, shop
from app.repository import snapshot


@pytest.fixture(scope="module")
def repo_data():
    folder = repository_folder() or ROOT.parent / "data"
    if not (folder / "raw/products.csv").exists():
        if (ROOT.parent / "PROJECT_CONTEXT.md").is_file():
            pytest.fail("The repository dataset is missing")
        pytest.skip("Standalone checkout without the repository dataset")
    return folder


def test_repository_preserves_every_price_stock_and_product_id(repo_data):
    items, docs = snapshot(repo_data)
    with (repo_data / "raw/products.csv").open(
        encoding="utf-8-sig", newline=""
    ) as source:
        records = list(csv.DictReader(source))
    assert len(items) == len(records) == 1000
    assert len({r["product_name"] for r in records}) == 857
    assert len({r["category"] for r in records}) == 10
    for r in records:
        match = items[r["product_id"].upper()]
        assert match["details"]["en"] == r["product_name"]
        assert match["price"] == Decimal(r["price"]) * 100
        assert match["stock"] == int(r["stock_quantity"])
        assert match["details"].get("reviews", 0) == int(r["review_count"])
    assert len(docs) == 28
    assert all(d["ar"] and d["en"] for d in docs)


def test_no_historical_shoppers_and_no_reseed_on_restart(cfg, repo_data):
    cfg = replace(cfg, repository_data=repo_data)
    db = Database(cfg.db)
    db.init(cfg)
    with db.write() as c:
        assert c.scalar(select(shop.c.source)) == "repository"
        assert not c.scalar(select(orders.c.id))
        assert not c.scalar(select(sessions.c.id))
        sku = catalog(c)[0]["sku"]
        c.execute(products.update().where(products.c.sku == sku).values(stock=0))
    db.init(replace(cfg, repository_data=repo_data / "missing"))
    with db.engine.connect() as c:
        assert c.scalar(select(products.c.stock).where(products.c.sku == sku)) == 0


def test_empty_shop_does_not_read_sample(cfg, tmp_path):
    db = Database(cfg.db)
    db.init(replace(cfg, demo=False, repository_data=tmp_path / "missing"))
    with db.engine.connect() as c:
        assert catalog(c) == []
        assert c.scalar(select(shop.c.knowledge)) == []


def test_repository_csv_rejects_bad_rows():
    sample = "product_id,product_name,category,subcategory,brand,price,stock_quantity,product_description\n"
    row = 'X-1,LG,Electronics,Headphones,LG,123.40,1,"multi\nline"\n'
    assert parse_csv(sample + row)["X-1"]["price"] == 12340
    for bad in (row + row, row.replace("123.40", "-10"), "x,broken\n"):
        with pytest.raises(ValueError):
            parse_csv(sample + bad)


def test_catalog_dialogue_and_original_policies(cfg, repo_data):
    cfg = replace(cfg, repository_data=repo_data)
    db = Database(cfg.db)
    db.init(cfg)
    with db.write() as c:
        key = open_session(c, "ar")
        items = {p["sku"]: p for p in catalog(c)}

    def ask(text):
        chat(db, cfg, key, text, uuid4().hex)
        with db.engine.connect() as c:
            s = session(c, key)
            msg = history(c, s["id"])[-1]
        return msg["body"], [items[k] for k in msg["data"].get("skus", [])], s["cart"]

    _, picks, _ = ask("رشحلي موبايل سامسونج في حدود 100")
    assert picks and all(
        p["brand"] == "Samsung"
        and p["subcategory"] == "Smartphones"
        and p["price"] <= 10000
        for p in picks
    )
    assert ask("ضيف الأول")[2] == {picks[0]["sku"]: 1}
    assert "14 يوم" in ask("ينفع ارجع المنتج؟")[0]
    assert "الدفع عند الاستلام فقط" in ask("طرق الدفع")[0]
    assert "2 to 4" in ask("How long does shipping take?")[0]
    assert "12 شهر" in ask("الضمان كام؟")[0]
    ask("من الأول")
    _, picks, _ = ask("عايز كوتشي نايك")
    assert picks and all(
        p["brand"] == "Nike" and "Sandals" not in p["en"] for p in picks
    )
    assert "127.25" in ask("LG Pixel13 Wireless Headphones بكام؟")[0]
