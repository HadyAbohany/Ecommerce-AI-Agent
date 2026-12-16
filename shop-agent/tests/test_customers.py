import csv
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_agent import STAFF, bag, buy, customer, msg

from app.api import create_app
from app.customers import external_key, import_history, summary
from app.db import Database, archive, customers, products, tickets

STORE = {"Authorization": "Bearer " + ("s" * 32)}


@pytest.fixture
def shop(cfg, repo_data):
    cfg = replace(
        cfg,
        repository_data=repo_data,
        customer_key="s" * 32,
        provider="local",
        wa_id="",
        ig_id="",
        hook_url="",
    )
    with TestClient(create_app(cfg)) as client:
        yield client


def grant(client, **params):
    response = client.post("/api/ops/customer-ticket", headers=STAFF, json=params)
    assert response.is_success
    return {"ticket": response.json()["ticket"]}


def enter(client, **params):
    return customer(client, grant(client, **params)["ticket"])


def ask(client, key, text):
    return msg(client, key, text, uuid4().hex)["messages"][-1]


def test_upgrade_imports_once_and_checks_every_line(shop, repo_data, cfg):
    db = shop.app.state.db
    with (repo_data / "raw/purchases.csv").open() as file:
        src = list(csv.DictReader(file))
    with db.engine.connect() as c:
        assert summary(c) == {
            "customers": 10000,
            "buyers": 1287,
            "orders": 1440,
            "lines": 1737,
        }
        expected = Counter(
            (
                external_key(r["user_id"]),
                external_key(r["order_id"]),
                r["product_id"].upper(),
                r["order_date"][:10],
                int(r["quantity"]),
                int(Decimal(r["unit_price"]) * 100),
            )
            for r in src
        )
        actual = Counter(
            (
                r.customer,
                r.receipt,
                r.item["sku"],
                r.purchased[:10],
                r.item["qty"],
                r.item["price"],
            )
            for r in c.execute(select(archive))
        )
        assert actual == expected
        assert set(customers.c.keys()) == {"id", "category"}
    with db.write() as c:
        c.execute(archive.delete())
        c.execute(customers.delete())
        c.execute(products.update().values(stock=0))
    for _ in range(2):
        db.init(replace(cfg, repository_data=repo_data))
        with db.engine.connect() as c:
            assert summary(c)["lines"] == 1737
            assert not c.scalar(select(products.c.sku).where(products.c.stock > 0))


def test_untrusted_clients_cannot_choose_accounts(shop):
    guest = customer(shop)
    assert shop.get("/api/purchases", headers=guest).status_code == 403
    assert shop.get("/api/ops/customer-archive", headers=guest).status_code == 403
    for route in ("ops", "store"):
        assert (
            shop.post(
                f"/api/{route}/customer-ticket", headers=guest, json={"user_id": "X"}
            ).status_code
            == 403
        )
    assert shop.post("/api/session", json={"user_id": "X"}).status_code == 422
    assert (
        shop.post(
            "/api/chat",
            headers=guest,
            json={"user_id": "X", "text": "my purchases", "event": "event123"},
        ).status_code
        == 422
    )
    assert ask(shop, guest, "أنا اشتريت إيه قبل كده؟")["data"]["kind"] == "sign_in"
    assert (
        shop.post(
            "/api/ops/customer-ticket", headers=STAFF, json={"user_id": "X"}
        ).status_code
        == 404
    )
    assert (
        shop.post(
            "/api/store/customer-ticket", headers=STORE, json={"sample": "returning"}
        ).status_code
        == 422
    )
    assert shop.get("/api/ops", headers=STORE).status_code == 403


def test_time_limited_ticket_logout_and_cross_customer_isolation(shop):
    expired = grant(shop, sample="new")
    with shop.app.state.db.write() as c:
        c.execute(tickets.update().values(created=0))
    assert shop.post("/api/session", json=expired).status_code == 401
    login = grant(shop, sample="returning")
    key = customer(shop, login["ticket"])
    assert shop.post("/api/session", json=login).status_code == 401
    assert shop.get("/api/me", headers=key).json()["customer_linked"]
    second = enter(shop, sample="new")
    assert not shop.get("/api/purchases", headers=second).json()["orders"]
    with (
        patch("app.chat.planner", side_effect=AssertionError),
        patch("app.chat.semantic", side_effect=AssertionError),
    ):
        orders = shop.get("/api/purchases", headers=key).json()["orders"]
        assert len(orders) > 0
        history = ask(shop, key, "أنا اشتريت ايه قبل كدا؟")
        assert history["data"]["kind"] == "history"
        assert all(line["en"] in history["body"] for o in orders for line in o["lines"])
        assert (
            "no recorded" in ask(shop, second, "What did I buy before?")["body"].lower()
        )
    assert shop.post("/api/logout", json={}, headers=key).is_success
    assert shop.get("/api/purchases", headers=key).status_code == 401


def test_store_link_and_new_purchases_between_visits(shop, repo_data):
    with (repo_data / "raw/users.csv").open() as file:
        buyer = next(csv.DictReader(file))["user_id"]

    def login():
        res = shop.post(
            "/api/store/customer-ticket", headers=STORE, json={"user_id": buyer}
        )
        assert res.is_success
        return customer(shop, res.json()["ticket"])

    a = login()
    p = next(p for p in shop.get("/api/catalog").json()["items"] if p["stock"])
    order = buy(shop, a, bag(shop, a, sku=p["sku"]))
    assert order.is_success
    obj = order.json()
    b = login()
    assert not shop.get("/api/me", headers=b).json()["orders"]
    past = shop.get("/api/purchases", headers=b).json()["orders"]
    latest = next(o for o in past if o["source"] == "shop")
    assert latest["lines"][0]["sku"] == p["sku"]
    assert "address" not in str(past) and "phone" not in str(past)
    assert shop.post(
        f"/api/orders/{obj['number']}/cancel", headers=a, json={}
    ).is_success
    assert not [
        o
        for o in shop.get("/api/purchases", headers=b).json()["orders"]
        if o["source"] == "shop"
    ]


def test_recommendations_are_explainable_available_and_actionable(shop):
    key = enter(shop, sample="returning")
    items = {p["sku"]: p for p in shop.get("/api/catalog").json()["items"]}
    orders = shop.get("/api/purchases", headers=key).json()["orders"]
    bought = {line["sku"] for o in orders for line in o["lines"]}
    first = ask(shop, key, "رشحلي حاجة على حسب مشترياتي")
    skus = first["data"]["skus"]
    assert skus and not set(skus) & bought
    assert "rank_recommendations" in first["data"]["tools"]
    assert "اشتريت قبل كده" in first["body"]
    assert items[skus[0]]["subcategory"] in {items[k]["subcategory"] for k in bought}
    compare = ask(shop, key, "قارن بينهم")
    assert compare["data"]["skus"] == skus
    ask(shop, key, "ضيف الأول")
    assert shop.get("/api/me", headers=key).json()["cart"] == {skus[0]: 1}
    with shop.app.state.db.write() as c:
        c.execute(products.update().where(products.c.sku == skus[1]).values(stock=0))
    new = ask(shop, key, "رشحلي على ذوقي في حدود 50")["data"]["skus"]
    assert not set(new) & (set(skus[:2]) | bought)
    assert all(items[k]["price"] <= 5000 for k in new)
    replay = ask(shop, key, "عايز نفس آخر طلب تاني")
    assert set(replay["data"]["skus"]) <= bought
    assert shop.get("/api/me", headers=key).json()["cart"] == {skus[0]: 1}


def test_first_visit_and_explicit_needs(shop):
    key = enter(shop, sample="new")
    items = {p["sku"]: p for p in shop.get("/api/catalog").json()["items"]}
    favorite = ask(shop, key, "my interests")["body"]
    picks = ask(shop, key, "my recommendations")
    assert "preferred category" in picks["body"]
    assert all(items[k]["category"] in favorite for k in picks["data"]["skus"])
    explicit = ask(shop, key, "رشحلي موبايل سامسونج في حدود ١٠٠")["data"]["skus"]
    assert explicit and all(
        items[k]["brand"] == "Samsung"
        and items[k]["subcategory"] == "Smartphones"
        and items[k]["price"] <= 10000
        for k in explicit
    )


def test_orphan_import_rolls_back(tmp_path, cfg):
    (tmp_path / "users.csv").write_text("user_id,preferred_category\nu1,Books\n")
    (tmp_path / "products.csv").write_text("product_id,product_name\nTEST,Book\n")
    (tmp_path / "purchases.csv").write_text(
        "user_id,product_id,quantity,unit_price,total_amount,purchase_id,order_id,order_date\nu2,TEST,1,2.00,2.00,p1,o1,2026-01-02\n"
    )
    db = Database(cfg.db)
    db.init(replace(cfg, demo=False))
    with pytest.raises(ValueError, match="purchases.csv"), db.write() as c:
        import_history(c, tmp_path, "EGP")
    with db.engine.connect() as c:
        assert summary(c)["customers"] == 0


def test_personal_request_respects_saved_interests_and_stock(shop):
    key = enter(shop, sample="returning")
    items = {p["sku"]: p for p in shop.get("/api/catalog").json()["items"]}
    assert shop.post(
        "/api/preferences",
        headers=key,
        json={"action": "save", "consent": True, "interests": "سماعات"},
    ).is_success
    combined = ask(shop, key, "اشتريت إيه قبل كده ورشحلي حاجة على ذوقي")
    assert "بالأسعار وقت الشراء" in combined["body"]
    assert "اهتماماتك المحفوظة" in combined["body"]
    skus = combined["data"]["skus"]
    assert skus and all(items[k]["subcategory"] == "Headphones" for k in skus)
    assert "skus" not in ask(shop, key, "رشحلي على ذوقي في حدود 1")["data"]
    with shop.app.state.db.write() as c:
        c.execute(products.update().values(stock=0))
    repeat = ask(shop, key, "Buy again")
    assert "unavailable" in repeat["body"] and "skus" not in repeat["data"]
    assert shop.get("/api/me", headers=key).json()["cart"] == {}


def test_store_handoff_disabled_without_own_key(api):
    assert (
        api.post(
            "/api/store/customer-ticket", headers=STAFF, json={"user_id": "anything"}
        ).status_code
        == 403
    )
