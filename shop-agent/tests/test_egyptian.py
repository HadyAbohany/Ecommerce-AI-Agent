"""Replay each dialogue through the local production chat path without network calls."""

from dataclasses import replace
from uuid import uuid4

import pytest
from conftest import shop_settings
from egyptian_cases import CASES, LG
from sqlalchemy import select

from app.catalog import catalog
from app.chat import chat, history, open_session, session
from app.db import Database, orders, products


@pytest.fixture(scope="module")
def small_shop(tmp_path_factory):
    cfg = shop_settings(tmp_path_factory.mktemp("small"))
    db = Database(cfg.db)
    db.init(cfg)
    try:
        yield db, cfg, {}
    finally:
        db.engine.dispose()


@pytest.fixture(scope="module")
def full_shop(tmp_path_factory, repo_data):
    cfg = replace(
        shop_settings(tmp_path_factory.mktemp("full")), repository_data=repo_data
    )
    db = Database(cfg.db)
    db.init(cfg)
    try:
        with db.write() as c:
            items = catalog(c)
            assert len(items) == 1000
            (sku,) = [p["sku"] for p in items if p["en"] == LG]
            c.execute(products.update().where(products.c.sku == sku).values(stock=0))
            names = {item["sku"]: item["en"] for item in items}
        yield db, cfg, names
    finally:
        db.engine.dispose()


def test_bank():
    conversations = [
        tuple(t["text"] for t in turns) for group in CASES.values() for turns in group
    ]
    assert len(set(conversations)) == len(conversations) == 200
    assert all(len(c) > 1 for c in conversations)


@pytest.mark.parametrize(
    "group,turns",
    [
        pytest.param(group, turns, id=f"{group}-{i:02d}")
        for group, cases in CASES.items()
        for i, turns in enumerate(cases, 1)
    ],
)
def test_dialogue(group, turns, request):
    db, cfg, names = request.getfixturevalue(
        "full_shop" if group == "catalog" else "small_shop"
    )

    def label(sku):
        return names.get(sku, sku)

    with db.write() as c:
        token = open_session(c, "ar")
    errors = []
    for turn in turns:
        text = turn["text"]
        chat(db, cfg, token, text, uuid4().hex)
        with db.engine.connect() as c:
            s = session(c, token)
            m = history(c, s["id"])[-1]
            assert m["role"] == "assistant"
            assert not c.scalar(select(orders.c.id).where(orders.c.sid == s["id"]))
        d = m["data"]
        result = {
            **d,
            "skus": [label(k) for k in d["skus"]] if d.get("skus") else None,
            "unavailable": label(d.get("unavailable")),
            "alternative_for": label(d.get("alternative_for")),
            "cart": {label(k): n for k, n in s["cart"].items()},
            "total": (s["quote"] or {}).get("total"),
            "ceiling": s["context"].get("ceiling"),
            "human": s["human"],
        }
        for key, expected in turn["expect"].items():
            actual = result.get(key)
            if key == "contains":
                actual = [x for x in expected if x in m["body"]]
            elif key == "tools":
                actual = [x for x in expected if x in d["actions"]]
            if actual != expected:
                errors.append(
                    f"{text} | {key}: {actual!r} != {expected!r} | {m['body'][:140]}"
                )
    assert not errors, "\n" + "\n".join(errors)


@pytest.mark.parametrize(
    "query",
    ["LG Pixel 999 موجود؟", "عندك سوني Pixel13؟", "Sony Air1 بكام؟", "ضيف LG Pixel999"],
)
def test_ambiguous_or_missing_model_does_not_reuse_previous_item(full_shop, query):
    db, cfg, _ = full_shop
    with db.write() as c:
        token = open_session(c, "ar")
    for text in ("سماعة LG X6", query, "ضيفها"):
        chat(db, cfg, token, text, uuid4().hex)
        with db.engine.connect() as c:
            s = session(c, token)
            d = history(c, s["id"])[-1]["data"]
        assert not s["cart"]
        if text == query:
            assert d["kind"] == "clarify"
            assert not d.get("skus")
            assert not s["context"].get("offer")


def test_split_model_digits_are_not_cart_quantities(full_shop):
    db, cfg, names = full_shop
    with db.write() as c:
        token = open_session(c, "ar")
    chat(db, cfg, token, "ضيف سماعة LG X 6", uuid4().hex)
    with db.engine.connect() as c:
        s = session(c, token)
    assert {names[k]: n for k, n in s["cart"].items()} == {"LG X6 Bluetooth Earbuds": 1}


def test_price_limit_after_sold_out_recommendation(cfg, repo_data):
    # Keep the film's prices local to this test. No reliance on video assets.
    from egyptian_cases import ASUS

    cfg = replace(cfg, repository_data=repo_data)
    db = Database(cfg.db)
    db.init(cfg)
    try:
        with db.write() as c:
            token = open_session(c, "ar")
            items = {p["en"]: p["sku"] for p in catalog(c)}
            c.execute(products.update().values(price=300000))
            c.execute(
                products.update()
                .where(products.c.sku == items[LG])
                .values(price=135000, stock=0)
            )
            c.execute(
                products.update()
                .where(products.c.sku == items[ASUS])
                .values(price=149000, stock=8)
            )

        def ask(text):
            chat(db, cfg, token, text, uuid4().hex)
            with db.engine.connect() as c:
                s = session(c, token)
                m = history(c, s["id"])[-1]
            return m["body"], m["data"], s["cart"]

        body, d, cart = ask("سماعة LG Pixel13 متاحة؟")
        assert d["unavailable"] == items[LG] and d["skus"] == [items[ASUS]]
        assert "1,540" in body and not cart
        body, d, cart = ask("آخري ١٥٠٠ بالشحن")
        assert d["kind"] == "clarify" and not d.get("skus")
        assert "1,540" in body and "بـ 40 ج.م" in body and not cart
        assert not ask("ضيفها")[2]
        assert not ask("ضيف ASUS Max14")[2]
        assert ask("طب ١٦٠٠ بالشحن")[1]["skus"] == [items[ASUS]]
        assert ask("ضيفها")[2] == {items[ASUS]: 1}
    finally:
        db.engine.dispose()


def test_english_price_limit_is_not_a_max_model(full_shop):
    from egyptian_cases import ASUS

    db, cfg, names = full_shop
    with db.write() as c:
        token = open_session(c, "en")
    chat(db, cfg, token, "ASUS headphones max 150", uuid4().hex)
    with db.engine.connect() as c:
        s = session(c, token)
        d = history(c, s["id"])[-1]["data"]
    assert s["context"]["ceiling"] == 150
    assert [names[k] for k in d["skus"]] == [ASUS]
    assert not s["cart"]
