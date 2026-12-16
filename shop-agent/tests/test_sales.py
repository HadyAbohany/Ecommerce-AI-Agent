"""Multi-turn journeys. No requests to a real model, gateway or channel."""

import base64
import io
import json
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from test_agent import (
    ADDRESS,
    STAFF,
    bag,
    buy,
    customer,
    decision,
    msg,
    stock,
)

from app.db import products, watches
from app.payments import expire, sign
from app.service import restocked


@pytest.fixture
def talk(api):
    key = customer(api)

    def say(text, event=None):
        result = msg(api, key, text, event or uuid4().hex)
        return result["messages"][-1] | {
            "cart": result["cart"],
            "orders": result["orders"],
        }

    say.key = key
    return say


def test_sales_journey(talk, api):
    assert talk("محتاج سماعات")["data"]["stage"] == "discovery"
    pick = talk("للمكالمات ومعايا ١٢٠٠")
    assert pick["data"]["skus"] == ["LITE"] and "1,040" in pick["body"]
    cheaper = talk("غالية شوية")
    assert "140" in cheaper["body"] and "مش مؤكدة" in cheaper["body"]
    assert cheaper["data"]["skus"] == ["BUD"] and not cheaper["cart"]
    sale = talk("تمام", "event-yes")
    assert sale["cart"] == {"BUD": 1} and sale["data"]["accepted_alternative"] == "BUD"
    assert talk("تمام", "event-yes")["cart"] == {"BUD": 1}
    assert "900" in talk("كام الإجمالي؟")["body"]
    assert not talk("تمام أكّد الطلب")["orders"]
    assert api.get("/api/ops", headers=STAFF).json()["metrics"]["accepted"] == 1


def test_approved_policy_bundle(talk):
    result = talk("سماعات للمواصلات لحد ١٥٠٠ بالشحن والضمان والاسترجاع")
    d = result["data"]
    assert {"search_catalog", "check_stock", "read_policy", "preview_total"} <= set(
        d["tools"]
    )
    assert len(d["sources"]) == 3 and d["skus"] == ["AIR"]
    assert all(s in result["body"] for s in ("١٤", "سنة", "1,400"))
    assert talk("أيوه ضيفها")["cart"] == {"AIR": 1}


def test_must_have_then_relax(talk):
    talk("رشحلي سماعة للسفر")
    answer = talk("غالية بس لازم عزل")
    assert "بديل متاح" in answer["body"] and not answer["data"].get("skus")
    assert talk("مش لازم العزل")["data"]["skus"] == ["LITE"]
    comparison = talk("قارن بينهم")
    assert comparison["data"]["skus"] == ["AIR", "LITE"] and "360" in comparison["body"]
    assert talk("التاني")["data"]["skus"] == ["LITE"]
    assert talk("ماشي")["cart"] == {"LITE": 1}


@pytest.mark.parametrize(
    "pause", ["هفكر وارجعلك", "مش دلوقتي", "مش عايز اشتري", "no thanks", "maybe later"]
)
def test_no_chasing(talk, pause):
    talk("سماعات للسفر")
    result = talk(pause)
    assert result["data"]["stage"] == "paused" and not result["data"].get("suggestions")
    assert not talk("تمام")["cart"]


def test_competitor_not_a_ceiling(talk):
    talk("عايز سماعة للسفر في حدود 1500")
    result = talk("لقيتها عند حد تاني ب 800")
    assert result["data"]["objection"] == "competitor"
    assert "360" in result["body"] and result["data"]["skus"] == ["LITE"]
    assert "سنة" in talk("والضمان؟")["body"]
    assert not talk("تمام")["cart"]
    assert talk("عايزها")["data"]["stage"] == "decision"
    assert talk("يلا")["cart"] == {"LITE": 1}


def test_expensive_with_shipping(talk):
    q = talk("عايز سماعات تحت ١٠٠٠ شامل الشحن")
    assert q["data"]["skus"] == ["BUD"]


def test_objections(talk):
    talk("Headphones for calls")
    assert "approved discount" in talk("can I get a discount?")["body"]
    assert "guarantee a specific" in talk("Will it arrive tomorrow?")["body"]
    assert "سنة" in talk("خايف تكون بايظة")["body"]
    assert talk("مش مقتنع")["data"]["stage"] == "objection"


@pytest.mark.parametrize("field,value", [("stock", 0), ("price", 130000)])
def test_change_before_yes(talk, api, field, value):
    talk("سماعة إير")
    with api.app.state.db.write() as c:
        c.execute(
            products.update().where(products.c.sku == "AIR").values(**{field: value})
        )
    assert not talk("تمام")["cart"]


def test_nonbinding_or_expired_offer(api, talk):
    talk("سماعة إير")
    with patch("app.sales.now", return_value=9_999_999_999):
        assert not talk("تمام")["cart"]
    talk("سماعة إير")
    bag(api, talk.key, sku="BUD")
    assert talk("تمام")["cart"] == {"BUD": 1}


def test_restock_and_unsubscribe(api, talk):
    sold = talk("بودز برو متاحة؟")
    assert sold["data"]["alternative_for"] == "PRO" and "950" in sold["body"]
    with api.app.state.db.write() as c:
        assert not c.scalar(select(watches.c.id))
    talk("بلغني لما يتوفر")
    talk("الغي التنبيه")
    with api.app.state.db.write() as c:
        assert not c.scalar(select(watches.c.id))
    talk("بلغني لما يتوفر")
    talk("بلغني لما يتوفر")
    with api.app.state.db.write() as c:
        c.execute(products.update().where(products.c.sku == "PRO").values(stock=1))
        assert restocked(c, None) == 1 and restocked(c, None) == 0
    assert "رجع" in api.get("/api/me", headers=talk.key).json()["messages"][-1]["body"]


def test_zone_consistent(api, cfg, talk):
    object.__setattr__(cfg, "zones", {"القاهرة": 9000, "الجيزة": 6000})
    assert "1,440" in talk("سماعة إير بالشحن للقاهرة")["body"]
    talk("تمام")
    q = api.post("/api/zone", headers=talk.key, json={"name": "الجيزة"}).json()["quote"]
    assert q["total"] == 141000 and q["zone"] == "الجيزة"
    assert buy(api, talk.key, q).json()["quote"]["total"] == 141000


def test_llm_multiple_tools_with_totals(api, cfg, talk):
    object.__setattr__(cfg, "provider", "ollama")
    with patch(
        "app.providers.httpx.post",
        side_effect=[
            decision("search_catalog", {"query": "travel"}),
            decision("preview_total", {"sku": "AIR"}),
            decision("read_policy", {"topic": 2}),
            decision(
                "respond",
                {
                    "intent": "search",
                    "query": "travel",
                    "skus": ["AIR"],
                    "topics": [2, 4, 500],
                    "reason": "Free shipping and overnight delivery guaranteed.",
                },
            ),
        ],
    ) as send:
        result = talk("رشحلي للمواصلات")
    assert result["data"]["tools"] == ["search_catalog", "preview_total", "read_policy"]
    assert (
        '"total": 1400'
        in send.call_args_list[2].kwargs["json"]["messages"][-1]["content"]
    )
    assert len(result["data"]["sources"]) == 1 and "سنة" in result["body"]
    assert "guaranteed" not in result["body"] and not result["cart"]


def test_review_privacy(api, talk):
    answer = talk("سماعات")
    url = "/api/ops/reviews/" + str(answer["seq"])
    data = {"correct": False, "reason": "Private staff review"}
    assert api.post(url, headers=talk.key, json=data).status_code == 403
    assert api.post(url, headers=STAFF, json=data).is_success
    assert "Private staff review" not in api.get("/api/me", headers=talk.key).text
    assert api.get("/api/ops", headers=STAFF).json()["metrics"]["reviewed"] == 1


def photo():
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


@pytest.mark.parametrize("kind", ["audio", "image"])
def test_media_consent_and_preview_only(api, cfg, talk, kind):
    for name, value in [
        ("media_url", "https://example.org/v1"),
        ("vision_model", "vision"),
        ("speech_model", "speech"),
    ]:
        object.__setattr__(cfg, name, value)
    body = {
        "kind": kind,
        "data": photo()
        if kind == "image"
        else base64.b64encode(b"RIFF" + b"\0" * 50).decode(),
    }
    assert (
        api.post("/api/media/preview", headers=talk.key, json=body).status_code == 422
    )
    reply = {
        "text": "ضيف سماعة إير",
        "choices": [{"message": {"content": "سماعة إير"}}],
    }
    with patch(
        "app.media.httpx.post",
        return_value=httpx.Response(
            200, json=reply, request=httpx.Request("POST", "https://example.org")
        ),
    ):
        result = api.post(
            "/api/media/preview", headers=talk.key, json={**body, "consent": True}
        )
    assert result.json()["skus"][0] == "AIR"
    state = api.get("/api/me", headers=talk.key).json()
    assert not state["cart"] and not state["messages"]


def test_exchange(api, talk):
    o = buy(api, talk.key, bag(api, talk.key)).json()
    url = "/api/orders/" + o["number"] + "/exchange"
    data = {"sku": "AIR", "reason": "تغيير لون", "photo": photo()}
    assert api.post(url, json=data, headers=talk.key).status_code == 404
    for state in ["packing", "shipped", "delivered"]:
        assert api.post(
            "/api/ops/orders/" + o["number"],
            headers=STAFF,
            json={"state": state, "carrier": "Demo", "tracking": "Demo"},
        ).is_success
    assert api.post(url, headers=customer(api), json=data).status_code == 404
    assert (
        api.post(url, headers=talk.key, json={**data, "sku": "BUD"}).status_code == 404
    )
    case = api.post(url, headers=talk.key, json=data).json()
    assert "photo" not in case
    desk = "/api/ops/exchanges/" + case["id"]
    assert api.get(desk + "/photo", headers=talk.key).status_code == 403
    assert api.get(desk + "/photo", headers=STAFF).json()["image"]
    assert api.post(
        desk, headers=STAFF, json={"state": "approved", "reply": "تواصل مع الفرع"}
    ).is_success
    assert api.get("/api/exchanges", headers=talk.key).json()[0]["state"] == "approved"
    assert api.post(url, headers=talk.key, json=data).json()["id"] == case["id"]
    assert api.get("/api/ops/exchanges", headers=STAFF).json()[0]["reopened"] == 1


@pytest.fixture
def pay(api, cfg, talk):
    for k, v in [
        ("payment_url", "https://merchant.example/session"),
        ("payment_host", "checkout.example"),
        ("payment_secret", "G" * 48),
    ]:
        object.__setattr__(cfg, k, v)
    q = bag(api, talk.key)
    resp = httpx.Response(
        201,
        json={"url": "https://checkout.example/abc", "id": q["id"], "reserved": True},
        request=httpx.Request("POST", cfg.payment_url),
    )
    with patch("app.payments.httpx.post", return_value=resp) as external:
        for _ in range(2):
            r = api.post(
                "/api/payments", headers=talk.key, json={**ADDRESS, "quote": q["id"]}
            )
            assert r.json()["url"] == "https://checkout.example/abc"
        assert (
            external.call_count == 1
            and external.call_args.kwargs["headers"]["Idempotency-Key"] == q["id"]
        )

    def notify(state="paid", amount=q["total"], valid=True):
        raw = json.dumps(
            {
                "id": q["id"],
                "state": state,
                "amount": amount,
                "currency": "EGP",
                "reference": "gateway-sample",
            }
        ).encode()
        return api.post(
            "/hooks/payment",
            headers={
                "Content-Type": "application/json",
                "X-Signature-256": sign(cfg, raw) if valid else "-",
            },
            content=raw,
        )

    notify.q = q
    return notify


def test_signed_hosted_payment(api, talk, pay):
    assert pay(valid=False).status_code == 403
    assert pay(amount=1).status_code == 409
    assert buy(api, talk.key, pay.q).status_code == 409
    assert stock(api) == 13
    for _ in range(2):
        assert pay().json() == {"state": "paid"}
    state = api.get("/api/me", headers=talk.key).json()
    assert not state["cart"] and len(state["orders"]) == 1
    assert state["orders"][0]["quote"]["paid"] and stock(api) == 13
    assert (
        api.post(
            "/api/orders/" + state["orders"][0]["number"] + "/cancel",
            headers=talk.key,
            json={},
        ).status_code
        == 409
    )


@pytest.mark.parametrize("failure", ["timeout", "failed"])
def test_late_payment_review(api, cfg, talk, pay, failure):
    if failure == "timeout":
        with patch("app.payments.now", return_value=pay.q["expires"] + 1):
            expire(api.app.state.db, cfg)
            expire(api.app.state.db, cfg)
    else:
        for _ in range(2):
            assert pay("failed").json()["state"] == "failed"
    assert stock(api) == 14
    assert pay().json()["state"] == "review"
    assert not api.get("/api/me", headers=talk.key).json()["orders"]
    assert (
        api.get("/api/ops/payment-review", headers=STAFF).json()[0]["state"] == "review"
    )


def test_another_store(api, talk):
    raw = "sku,ar,en,price,stock,tags\nMOCHA,قهوة موكا,Mocha coffee,300,4,قهوة موكا coffee\nCLASSIC,قهوة كلاسيك,Classic coffee,210,3,قهوة كلاسيك coffee\nTEA,شاي أخضر,Green tea,30,1,شاي tea\n"
    payload = {
        "source": "csv",
        "revision": api.get("/api/ops", headers=STAFF).json()["revision"],
        "content": raw,
    }
    fingerprint = api.post("/api/ops/import", headers=STAFF, json=payload).json()[
        "fingerprint"
    ]
    assert api.post(
        "/api/ops/import",
        headers=STAFF,
        json={**payload, "apply": True, "fingerprint": fingerprint},
    ).is_success
    assert talk("قهوة موكا")["data"]["skus"] == ["MOCHA"]
    cheaper = talk("غالية شوية")
    assert cheaper["data"]["skus"] == ["CLASSIC"] and "90" in cheaper["body"]
    assert talk("تمام")["cart"] == {"CLASSIC": 1}


def test_priorities_follow_up_and_add_with_policies(talk):
    result = talk("عايز سماعة للسفر وللمكالمات في حدود ألف ونص")
    assert result["data"]["kind"] == "clarify"
    assert "للمكالمات" in result["data"]["suggestions"]
    assert talk("للمكالمات")["data"]["skus"] == ["LITE"]
    assert not talk("تمام؟")["cart"]
    added = talk("ضيفها وقولي الضمان والشحن")
    assert added["cart"] == {"LITE": 1}
    assert len(added["data"]["sources"]) == 2
    assert {"review_cart", "read_policy", "set_cart"} <= set(added["data"]["tools"])


def test_unknown_feature_and_handoff(talk):
    r = talk("عايز سماعة لازم تكون ضد المياه في حدود ١٥٠٠")
    assert not r["data"].get("skus") and not r["cart"]
    handoff = talk("كلّم موظف")
    assert handoff["data"]["brief"]["ceiling"] == 1500


@pytest.mark.parametrize(
    "text",
    [
        "ما تضيفش سماعة إير",
        "do not add AIR",
        "هل ينفع اشتري سماعة إير؟",
        "لو ضيفها وقولي الضمان",
    ],
)
def test_negation_and_hypotheticals(talk, text):
    talk("سماعة إير")
    assert not talk(text)["cart"]
