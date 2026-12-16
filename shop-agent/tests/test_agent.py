import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import select

from app.agent import planner
from app.catalog import validate_items
from app.channels import deliver, drain_one
from app.db import outbox, products
from app.sources import shopify, woo

STAFF = {"Authorization": "Bearer " + "x" * 32}
ADDRESS = {
    "name": "Sample Customer",
    "phone": "01000000000",
    "address": "Demo store, Cairo",
    "confirmed": True,
}


def customer(api, ticket=""):
    r = api.post("/api/session", json={"ticket": ticket})
    return {"Authorization": "Bearer " + r.json()["token"]}


def bag(api, key, qty=1, sku="AIR", current=None):
    return api.post(
        "/api/cart", headers=key, json={"sku": sku, "qty": qty, "current": current}
    ).json()["quote"]


def buy(api, key, q):
    return api.post("/api/orders", headers=key, json={**ADDRESS, "quote": q["id"]})


def msg(api, key, text, event="event000"):
    r = api.post("/api/chat", headers=key, json={"text": text, "event": event})
    assert r.status_code == 200, r.text
    return r.json()


def stock(api):
    return next(
        p["stock"] for p in api.get("/api/catalog").json()["items"] if p["sku"] == "AIR"
    )


def test_context_and_budget(api):
    k = customer(api)
    m = msg(api, k, "عايز سماعات تحت ١٥٠٠ جنيه")
    assert set(m["messages"][-1]["data"]["skus"]) == {"AIR", "BUD", "LITE"}
    second = m["messages"][-1]["data"]["skus"][1]
    m = msg(api, k, "ضيف التاني", "event002")
    assert m["cart"] == {second: 1}
    assert msg(api, k, "ضيف التاني", "event002")["cart"] == {second: 1}
    assert stock(api) == 14


def test_cart_and_duplicate_confirm(api):
    k = customer(api)
    a = bag(api, k)
    b = bag(api, k, 2, "BUD", a["id"])
    assert a["fee"] == 5000 and b["fee"] == 0 and b["total"] == 305000
    assert buy(api, k, a).status_code == 409
    assert (
        api.post(
            "/api/orders",
            headers=k,
            json={**ADDRESS, "quote": b["id"], "confirmed": False},
        ).status_code
        == 422
    )
    o = buy(api, k, b).json()
    assert o["number"] == buy(api, k, b).json()["number"]
    assert stock(api) == 13
    assert "delivery" not in o
    assert len(api.get("/api/me", headers=k).json()["orders"]) == 1


def test_cancel_restore_once_and_isolation(api):
    k, other = customer(api), customer(api)
    o = buy(api, k, bag(api, k)).json()
    path = "/api/orders/" + o["number"] + "/cancel"
    assert api.post(path, headers=other, json={}).status_code == 404
    assert not api.get("/api/me", headers=other).json()["orders"]
    assert o["number"] not in msg(api, other, o["number"])["messages"][-1]["body"]
    for _ in range(2):
        assert api.post(path, headers=k, json={}).json()["state"] == "cancelled"
    assert stock(api) == 14


def test_fulfilment(api):
    k = customer(api)
    o = buy(api, k, bag(api, k)).json()
    path = "/api/ops/orders/" + o["number"]
    assert api.post(path, headers=k, json={"state": "packing"}).status_code == 403

    def move(state, **extra):
        return api.post(path, headers=STAFF, json=dict(state=state, **extra))

    assert move("delivered").status_code == 409
    assert move("packing").status_code == 200
    assert move("shipped").status_code == 422
    assert move("shipped", carrier="Demo", tracking="TEST42").status_code == 200
    assert "TEST42" in msg(api, k, "فين طلبي؟")["messages"][-1]["body"]
    assert move("delivered").status_code == 200
    assert api.get("/api/ops", headers=STAFF).json()["metrics"]["delivered"] == 140000


def test_concurrent_last_unit(api):
    a, b = customer(api), customer(api)
    with api.app.state.db.write() as c:
        c.execute(products.update().where(products.c.sku == "AIR").values(stock=1))
    one, two = bag(api, a), bag(api, b)
    with ThreadPoolExecutor(2) as pool:
        r = list(
            pool.map(lambda pair: buy(api, *pair).status_code, [(a, one), (b, two)])
        )
    assert sorted(r) == [200, 409] and stock(api) == 0


def test_changed_price_and_expiry(api):
    k = customer(api)
    q = bag(api, k)
    with patch("app.commerce.now", return_value=q["expires"] + 1):
        assert buy(api, k, q).status_code == 409
    with api.app.state.db.write() as c:
        c.execute(products.update().where(products.c.sku == "AIR").values(price=70))
    assert buy(api, k, q).status_code == 409
    assert stock(api) == 14


def test_import_is_reviewed_and_atomic(api):
    raw = "sku,ar,en,price,stock\nONE,مثال,Example,50,3\n"

    def publish(text, **opts):
        return api.post(
            "/api/ops/import",
            headers=STAFF,
            json=dict(source="csv", revision=1, content=text, **opts),
        )

    assert publish(raw + "ONE,مثال,Example,50,3").status_code == 422
    preview = publish(raw).json()
    assert preview["removed"] == 6
    assert stock(api) == 14
    assert publish(raw, apply=True, fingerprint="old").status_code == 409
    assert (
        publish(raw, apply=True, fingerprint=preview["fingerprint"]).status_code == 200
    )
    assert len(api.get("/api/catalog").json()["items"]) == 1
    assert publish(raw).status_code == 409


def test_handoff(api):
    k = customer(api)
    assert msg(api, k, "عايز أكلم موظف")["human"]
    x = msg(api, k, "hello", "event001")
    assert x["messages"][-1]["role"] == "customer"
    sid = api.get("/api/ops", headers=STAFF).json()["sessions"][0]["id"]
    path = "/api/ops/chat/" + sid
    assert (
        api.post(
            path, headers=STAFF, json={"action": "reply", "text": "Hello there"}
        ).status_code
        == 200
    )
    assert api.get("/api/me", headers=k).json()["messages"][-1]["body"] == "Hello there"
    assert api.post(path, headers=STAFF, json={"action": "resume"}).status_code == 200
    assert not msg(api, k, "hello", "event002")["human"]


@pytest.mark.parametrize(
    "query,expected",
    [
        ("عايز ارجع المنتج", "١٤"),
        ("warranty", "one year"),
        ("قارن بين المنتجات", "مقارنة"),
        ("هل متاح سماعة لايت", "لايت"),
        ("shipping", "days"),
        ("الضمان كام سنة", "سنة"),
    ],
)
def test_answers(api, query, expected):
    r = msg(api, customer(api), query)
    assert expected in r["messages"][-1]["body"]


def test_remote_ai_fallback(cfg):
    object.__setattr__(cfg, "gemini", "mock")
    with patch("app.providers.httpx.post", side_effect=httpx.ConnectError("offline")):
        assert planner(cfg, "سماعات", [], {})[1] == "fallback"
    res = decision("respond", {"intent": "add", "query": "air"})
    with patch("app.providers.httpx.post", return_value=res):
        plan, engine = planner(cfg, "recommend something", [], {})
    assert plan.intent == "search" and engine == "gemini"


@pytest.mark.parametrize("channel", ["whatsapp", "instagram"])
def test_channels_link_replay_and_signature(api, channel, cfg):
    if channel == "whatsapp":
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "shop"},
                                "messages": [
                                    {
                                        "from": "client",
                                        "id": "msg1",
                                        "text": {"body": "سماعات"},
                                    }
                                ],
                            }
                        }
                    ]
                }
            ],
        }
    else:
        payload = {
            "object": "instagram",
            "entry": [
                {
                    "id": "insta",
                    "messaging": [
                        {
                            "sender": {"id": "client"},
                            "message": {"mid": "msg1", "text": "سماعات"},
                        }
                    ],
                }
            ],
        }
    raw = json.dumps(payload).encode()
    headers = {"content-type": "application/json"}
    assert api.post("/hooks/meta", headers=headers, content=raw).status_code == 403
    headers["X-Hub-Signature-256"] = (
        "sha256=" + hmac.digest(b"secret", raw, "sha256").hex()
    )
    for _ in range(2):
        assert api.post("/hooks/meta", headers=headers, content=raw).status_code == 200
    with api.app.state.db.engine.connect() as c:
        jobs = c.execute(select(outbox)).mappings().all()
        assert len(jobs) == 1 and jobs[0]["target"] == channel
        ticket = jobs[0]["payload"]["body"].split("#ticket=")[1]
    key = customer(api, ticket)
    assert len(api.get("/api/me", headers=key).json()["messages"]) == 2
    assert api.post("/api/session", json={"ticket": ticket}).status_code == 401
    with patch("app.channels.httpx.post") as http:
        assert deliver(cfg, jobs[0]) == "sent"
        assert http.call_args.args[0].endswith("/messages")


def test_signed_order_queue(api, cfg):
    k = customer(api)
    buy(api, k, bag(api, k))
    with patch("app.channels.httpx.post") as http:
        assert drain_one(api.app.state.db, cfg)
        kw = http.call_args.kwargs
        assert (
            kw["headers"]["X-Signature-256"]
            == "sha256="
            + hmac.digest(cfg.hook_key.encode(), kw["content"], "sha256").hex()
        )
        assert not drain_one(api.app.state.db, cfg)


def test_store_importers(cfg, monkeypatch):
    for k, v in {
        "SHOPIFY_URL": "https://example.org",
        "SHOPIFY_TOKEN": "test",
        "SHOPIFY_VERSION": "vtest",
        "WOO_URL": "https://example.org",
        "WOO_KEY": "test",
        "WOO_SECRET": "test",
        "WOO_CURRENCY": "EGP",
    }.items():
        monkeypatch.setenv(k, v)

    def mock(req):
        if req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "type": "simple",
                        "id": 1,
                        "name": "test",
                        "price": "40",
                        "stock_quantity": 3,
                        "stock_status": "instock",
                        "permalink": "https://example.org",
                    }
                ],
            )
        node = {
            "id": "test/1",
            "sku": "one",
            "title": "Test",
            "price": {"currencyCode": "EGP", "amount": "40"},
            "quantityAvailable": 3,
            "availableForSale": True,
        }
        p = {
            "title": "t",
            "variants": {"nodes": [node], "pageInfo": {"hasNextPage": False}},
            "onlineStoreUrl": "",
            "description": "test",
        }
        return httpx.Response(
            200,
            json={
                "data": {"products": {"nodes": [p], "pageInfo": {"hasNextPage": False}}}
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock)) as c:
        for fn in (woo, shopify):
            assert next(iter(validate_items(fn(c, cfg)).values()))["price"] == 4000


def test_custom_policy_and_fee(api):
    payload = {
        "source": "docs",
        "revision": 1,
        "content": json.dumps(
            [
                {
                    "title": "Pickup",
                    "tags": "استلام فرع pickup",
                    "ar": "من فرع مصر الجديدة",
                    "en": "From Heliopolis",
                }
            ]
        ),
    }
    post = lambda p: api.post("/api/ops/import", headers=STAFF, json=p)
    stamp = post(payload).json()["fingerprint"]
    assert post(dict(payload, apply=True, fingerprint=stamp)).status_code == 200
    answer = msg(api, customer(api), "فين الفرع")["messages"][-1]
    assert answer["data"]["source"] == "Pickup" and "الجديدة" in answer["body"]


def test_hybrid_and_semantic_failure(cfg):
    from app.agent import Plan
    from app.retrieval import policy, semantic

    object.__setattr__(cfg, "gemini", "mock")
    object.__setattr__(cfg, "embeddings", True)
    docs = [{"title": "Delivery", "tags": "ship", "ar": "الشحن", "en": "Shipping"}]
    with patch("app.retrieval.embed", side_effect=[[[1, 0]], [[1, 0]]]):
        scores = semantic(cfg, "When will it arrive?", docs)
        assert policy(docs, {"arrive"}, Plan(), scores) == docs[0]
    with patch("app.retrieval.embed", side_effect=httpx.ConnectError("offline")):
        assert semantic(cfg, "When?", docs) == []


def test_fulfillment_hook_and_revocation(api, cfg):
    object.__setattr__(cfg, "status_key", "s" * 32)
    k = customer(api)
    order = buy(api, k, bag(api, k))
    url = "/hooks/fulfillment/" + order.json()["number"]
    assert api.post(url, headers=k, json={"state": "packing"}).status_code == 403
    r = api.post(
        url, headers={"Authorization": "Bearer " + "s" * 32}, json={"state": "packing"}
    )
    assert r.status_code == 200 and "delivery" not in r.json()
    assert api.post("/api/logout", headers=k, json={}).status_code == 200
    assert api.get("/api/me", headers=k).status_code == 401


def test_policy_fee_exact_product_and_limits(api):
    k = customer(api)
    a = msg(api, k, "الشحن بكام؟")
    assert "50" in a["messages"][-1]["body"]
    b = msg(api, k, "سماعة إير بكام؟", "event010")
    assert b["messages"][-1]["data"]["skus"] == ["AIR"]
    assert msg(api, k, "ضيف 99 سماعة إير", "event020")["cart"] == {}
    assert msg(api, k, "ضيف اتنين سماعة إير", "event030")["cart"] == {"AIR": 2}


def decision(name, args):
    return httpx.Response(
        200,
        request=httpx.Request("POST", "https://test"),
        json={
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "type": "function",
                                "id": "call_" + name,
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(args),
                                },
                            }
                        ],
                    }
                }
            ]
        },
    )


@pytest.mark.parametrize(
    "provider,host",
    [
        ("gemini", "generativelanguage.googleapis.com"),
        ("openai", "api.openai.com"),
        ("ollama", "127.0.0.1"),
        ("compatible", "custom.example"),
    ],
)
def test_model_calls_read_tools_and_combines_evidence(api, cfg, provider, host):
    for field, value in [
        ("provider", provider),
        ("gemini", "mock"),
        ("openai_key", "mock"),
        ("custom_url", "https://custom.example/v1"),
        ("custom_model", "m"),
    ]:
        object.__setattr__(cfg, field, value)
    with patch(
        "app.providers.httpx.post",
        side_effect=[
            decision("search_catalog", {"query": "headphones"}),
            decision("read_policy", {"topic": 0}),
            decision(
                "respond",
                {
                    "intent": "search",
                    "skus": ["NONEXISTENT", "AIR"],
                    "query": "travel",
                    "topic": 0,
                    "reason": "اختيار مناسب للسفر.",
                },
            ),
        ],
    ) as http:
        m = msg(api, customer(api), "محتاج سماعات للمواصلات، وينفع أرجعها؟")
    r = m["messages"][-1]
    assert http.call_count == 3 and host in http.call_args.args[0]
    assert r["data"]["skus"] == ["AIR"]
    assert r["data"]["tools"] == ["search_catalog", "read_policy"]
    assert r["data"]["engine"] == provider and not m["cart"]
    assert "١٤" in r["body"] and "1,350" in r["body"]
    assert "NONEXISTENT" not in r["body"]


def test_preference_retention(api):
    k = customer(api)
    a = msg(api, k, "رشحلي منتج")
    assert a["messages"][-1]["data"]["kind"] == "clarify"
    b = msg(api, k, "هيدفون للسفر في حدود ١٥٠٠", "event012")
    assert b["messages"][-1]["data"]["skus"][0] == "AIR"
    cheaper = msg(api, k, "طب حاجة أرخص", "event013")
    assert "AIR" not in cheaper["messages"][-1]["data"]["skus"]
    assert "LITE" in cheaper["messages"][-1]["data"]["skus"]


def test_unknown_tool_fails_closed(api, cfg):
    object.__setattr__(cfg, "provider", "ollama")
    with patch("app.providers.httpx.post", return_value=decision("confirm_order", {})):
        r = msg(api, customer(api), "a product")
    assert r["messages"][-1]["data"]["engine"] == "fallback"
    assert r["orders"] == [] and r["cart"] == {}


def test_egyptian_followups_and_reversible_cart(api):
    k = customer(api)
    for i, q in enumerate(
        (
            "رشحلي منتج",
            "محتاج سماعات في حدود ١٥٠٠ للسفر",
            "طب حاجة أرخص للجيم",
            "ضيف الأول",
        )
    ):
        r = msg(api, k, q, f"followup{i}")
    assert r["cart"] == {"BUD": 1}
    assert "900" in msg(api, k, "هتوصلي بكام", "followup4")["messages"][-1]["body"]
    assert "سنة" in msg(api, k, "والضمان", "followup5")["messages"][-1]["body"]
    assert msg(api, k, "خليها اتنين", "followup6")["cart"] == {"BUD": 2}
    assert msg(api, k, "شيلها من السلة", "followup7")["cart"] == {}
    assert (
        msg(api, k, "عاصمة فرنسا", "followup8")["messages"][-1]["data"]["kind"]
        == "unanswered"
    )


def test_money_and_custom_feed(cfg, monkeypatch):
    from app.sources import generic

    monkeypatch.setenv("FEED_URL", "https://example.org/items")
    items = [{"ar": "بن", "sku": "COFFEE", "price": "170.75", "stock": 2}]
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"items": items, "currency": "EGP"})
        )
    ) as client:
        result = validate_items(generic(client, cfg))
        assert result["COFFEE"]["price"] == 17075


def test_changing_budget(api):
    k = customer(api)
    q = msg(api, k, "ميزانيتي ٩٠٠")
    assert q["messages"][-1]["data"]["kind"] == "clarify"
    assert msg(api, k, "سماعات", "budget002")["messages"][-1]["data"]["skus"] == ["BUD"]
    assert (
        "AIR"
        in msg(api, k, "ممكن لحد ١٬٥٠٠", "budget003")["messages"][-1]["data"]["skus"]
    )


def test_unknown_item_does_not_add_previous_choice(api):
    k = customer(api)
    msg(api, k, "سماعة إير")
    assert msg(api, k, "ضيف ايفون", "add-event-1")["cart"] == {}
