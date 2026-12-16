from unittest.mock import patch

import httpx
from test_agent import STAFF, bag, buy, customer, msg

from app.db import now, products, reminders
from app.retention import deliver_due

LINKS = [
    {
        "base": "LITE",
        "target": "AIR",
        "mode": "upgrade",
        "ar": "عزل للسفر",
        "en": "Noise cancellation for travel",
    },
    {
        "base": "BUD",
        "target": "PULSE",
        "mode": "extra",
        "ar": "تتبّع التمرين",
        "en": "Activity tracking",
    },
]
DISCOUNT = {"sku": "AIR", "percent": 20, "floor": 120000, "minimum": 1}


def publish(api, **rules):
    r = api.get("/api/ops/brand", headers=STAFF).json()
    r["rules"].update(rules)
    x = api.post("/api/ops/brand", headers=STAFF, json=r)
    assert x.is_success, x.text
    return x.json()


def talk(api, key):
    n = iter(range(300))

    def ask(text):
        state = msg(api, key, text, f"journey{next(n):04}")
        return state["messages"][-1] | {"cart": state["cart"], "q": state["quote"]}

    return ask


def test_brand_and_consent(api):
    publish(api, links=LINKS, greeting_ar="أهلا في متجرنا")
    ask = talk(api, customer(api))
    assert "متجرنا" in ask("أهلا")["body"]
    assert "فيه موديل أعلى؟" in ask("سماعة لايت")["data"]["suggestions"]
    offer = ask("فيه موديل أعلى؟")
    assert not offer["cart"] and "360" in offer["body"] and "1,400" in offer["body"]
    assert ask("اقبل العرض")["cart"] == {"AIR": 1}
    ask = talk(api, customer(api))
    assert ask("ضيف بودز ميني")["cart"] == {"BUD": 1}
    assert "2,950" in ask("إيه اللي يكمله؟")["body"]
    assert ask("تمام")["cart"] == {"BUD": 1, "PULSE": 1}


def test_no_out_of_budget_or_stale(api):
    publish(api, links=LINKS)
    ask = talk(api, customer(api))
    ask("سماعة لايت في حدود ١١٠٠")
    assert "offer_type" not in ask("ترقية")["data"]
    assert not ask("تمام")["cart"]
    ask("ابدأ من جديد")
    ask("ضيف سماعة لايت")
    assert ask("ترقية")["data"]["offer_type"] == "upgrade"
    with api.app.state.db.write() as c:
        c.execute(products.update().where(products.c.sku == "AIR").values(stock=0))
    assert ask("تمام")["cart"] == {"LITE": 1}


def test_discount_ceiling_order_and_refusal(api):
    key = customer(api)
    ask = talk(api, key)
    publish(api, discounts=[DISCOUNT])
    ask("سماعة إير")
    assert "1,275" in ask("ممكن خصم؟")["body"]
    assert "1,200" in ask("آخر سعر")["body"]
    assert not ask("مش دلوقتي")["cart"]
    ask("اخر سعر لسماعة إير")
    state = ask("اقبل العرض")
    q = state["q"]
    assert q["total"] == 125000 and q["discount"] == 15000
    assert "1,250" in ask("السلة")["body"]
    assert buy(api, key, q).json()["quote"]["total"] == 125000


def test_new_discount_policy_voids_old_offer(api):
    key = customer(api)
    ask = talk(api, key)
    publish(api, discounts=[DISCOUNT])
    ask("سماعة إير")
    ask("ممكن خصم")
    publish(api, discounts=[])
    assert not ask("اقبل العرض")["cart"]


def test_long_term_opt_in(api):
    first, second = customer(api), customer(api)

    def pref(k, **payload):
        return api.post("/api/preferences", headers=k, json=payload)

    assert pref(first, action="save", interests="سفر").status_code == 422
    token = pref(first, action="save", interests="سفر", consent=True).json()["token"]
    assert api.get("/api/me", headers=second).json()["preferences"] is None
    assert pref(second, action="restore", token=token).is_success
    assert talk(api, second)("رشحلي على ذوقي")["data"]["skus"] == ["AIR"]
    assert pref(second, action="forget").is_success
    assert pref(first, action="restore", token=token).status_code == 404
    assert not api.get("/api/me", headers=first).json()["preferences"]


def test_reminder_opt_in_once(api, cfg):
    key = customer(api)
    db = api.app.state.db
    q = bag(api, key)

    def run():
        with db.write() as c:
            c.execute(reminders.update().values(due=now() - 1))
        deliver_due(db, cfg)

    run()
    assert not api.get("/api/me", headers=key).json()["messages"]
    assert api.post("/api/reminder", headers=key, json={"enabled": True}).is_success
    run()
    run()
    assert len(api.get("/api/me", headers=key).json()["messages"]) == 1
    bag(api, key, 2, current=q["id"])
    api.post("/api/reminder", headers=key, json={"enabled": True})
    api.post("/api/reminder", headers=key, json={"enabled": False})
    run()
    assert len(api.get("/api/me", headers=key).json()["messages"]) == 1


def test_lesson_lifecycle(api):
    ask = talk(api, customer(api))
    query = "هل متاح تغليف هدايا"
    m = ask(query)
    assert api.post(
        "/api/ops/reviews/" + str(m["seq"]),
        headers=STAFF,
        json={"correct": False, "reason": "test"},
    ).is_success
    data = {
        "seq": m["seq"],
        "question": query,
        "answer": "ممكن تطلب تغليف الهدية من فريقنا",
    }
    key = api.post("/api/ops/lessons", headers=STAFF, json=data).json()["id"]
    assert ask(query)["body"] != data["answer"]
    url = "/api/ops/lessons/" + key
    assert (
        api.post(url, headers=customer(api), json={"state": "approved"}).status_code
        == 403
    )
    assert api.post(url, headers=STAFF, json={"state": "approved"}).is_success
    assert ask(query + "؟")["body"] == data["answer"]
    assert api.post(url, headers=STAFF, json={"state": "revoked"}).is_success
    assert ask(query)["body"] != data["answer"]


def test_carrier_and_return(api, cfg):
    key = customer(api)
    publish(api, auto_return_days=14, discounts=[DISCOUNT])
    ask = talk(api, key)
    ask("سماعة إير")
    ask("اخر سعر")
    q = ask("اقبل العرض")["q"]
    object.__setattr__(cfg, "carrier_url", "https://carrier.example")
    object.__setattr__(cfg, "carrier_key", "test")
    assert buy(api, key, q).status_code == 409

    def reply(data):
        return httpx.Response(
            200, json=data, request=httpx.Request("POST", cfg.carrier_url)
        )

    with patch(
        "app.carrier.httpx.post",
        return_value=reply(
            {"currency": "EGP", "fee": 6700, "rate_id": "rate1", "expires": now() + 600}
        ),
    ):
        q = api.post("/api/shipping/rate", headers=key, json={}).json()
    assert q["total"] == 126700
    number = buy(api, key, q).json()["number"]
    for stage in ["packing", "shipped"]:
        assert api.post(
            "/api/ops/orders/" + number,
            headers=STAFF,
            json={"state": stage, "tracking": "scan123", "carrier": "Demo"},
        ).is_success
    url = "/api/orders/" + number
    with patch(
        "app.carrier.httpx.post",
        return_value=reply(
            {"tracking": "scan123", "event": "signed", "state": "delivered"}
        ),
    ):
        assert api.get(url + "/tracking", headers=customer(api)).status_code == 404
        assert api.get(url + "/tracking", headers=key).json()["state"] == "delivered"
    data = {"sku": "AIR", "qty": 1, "reason": "تغيير رأي", "unused": True}
    result = api.post(url + "/returns", headers=key, json=data).json()
    assert result["state"] == "authorized" and result["amount"] == 120000
    assert (
        api.post(url + "/returns", headers=key, json=data).json()["id"] == result["id"]
    )
    assert (
        api.post(
            url + "/exchange", headers=key, json={"sku": "AIR", "reason": "تغيير لون"}
        ).status_code
        == 409
    )
    path = "/api/ops/returns/" + result["id"]
    for state in ("received", "refund_pending", "refunded"):
        if state == "refunded":
            assert (
                api.post(
                    path, headers=STAFF, json={"state": state, "reply": "تم الاستلام"}
                ).status_code
                == 422
            )
        assert api.post(
            path,
            headers=STAFF,
            json={"state": state, "reply": "متابعة الطلب", "reference": "sample"},
        ).is_success
    assert api.get("/api/returns", headers=key).json()[0]["state"] == "refunded"


def test_counteroffer_preserves_merchant_floor(api):
    publish(api, discounts=[DISCOUNT])
    key = customer(api)
    ask = talk(api, key)
    ask("سماعة إير")
    ask("فيه خصم؟")
    assert "1,240" in ask("طب ينفع ١٢٤٠")["body"]
    last = ask("خليها ب١٠٠٠")
    assert "1,200" in last["body"] and not last["cart"]
    assert ask("تمام")["q"]["total"] == 125000


def test_automatic_exchange_policy_and_refund_isolation(api):
    publish(api, auto_exchange_days=14)
    key = customer(api)
    number = buy(api, key, bag(api, key)).json()["number"]
    for state in ["packing", "shipped", "delivered"]:
        assert api.post(
            "/api/ops/orders/" + number,
            headers=STAFF,
            json={"state": state, "tracking": "mock", "carrier": "Mock"},
        ).is_success
    url = "/api/orders/" + number
    r = api.post(
        url + "/exchange", headers=key, json={"sku": "AIR", "reason": "لون مختلف"}
    )
    assert r.json()["state"] == "approved"
    assert (
        api.post(
            url + "/returns",
            headers=key,
            json={"sku": "AIR", "reason": "لون مختلف", "qty": 1, "unused": True},
        ).status_code
        == 409
    )


def test_model_inference_no_authority(api, cfg):
    object.__setattr__(cfg, "local_dialogue", "fake")
    key = customer(api)
    ask = talk(api, key)
    with patch(
        "app.dialogue.interpret",
        return_value={
            "use": "calls",
            "concern": "none",
            "intent": "add",
            "discount": 100,
        },
    ):
        choice = ask("طول اليوم على زووم تيمز")
    assert choice["data"]["skus"] == ["LITE"] and not choice["cart"]


def test_automatic_memory_size_and_interest(api):
    key = customer(api)
    api.post(
        "/api/preferences",
        headers=key,
        json={"action": "save", "interests": "سفر", "consent": True},
    )
    assert talk(api, key)("رشحلي منتج")["data"]["skus"] == ["AIR"]


def test_chat_payment_never_creates_a_link_without_checkout(api, cfg):
    key = customer(api)
    ask = talk(api, key)
    assert "مش مفعّل" in ask("لينك الدفع")["body"]
    object.__setattr__(cfg, "payment_url", "https://merchant.example/checkout")
    bag(api, key)
    with patch("app.payments.httpx.post") as post:
        assert ask("ممكن رابط الدفع")["data"]["kind"] == "cart"
        assert "مفيش" in ask("حالة الدفع")["body"]
        post.assert_not_called()


def test_memory_deleted_and_keep_actor_scope(api):
    key = customer(api)
    profile = api.post(
        "/api/preferences",
        headers=key,
        json={"action": "save", "size": "XL", "consent": True},
    ).json()
    ask = talk(api, key)
    ask("ابدأ من جديد")
    assert "XL" in ask("مقاسي ايه")["body"]
    assert api.post("/api/logout", headers=key, json={}).is_success
    assert (
        api.post(
            "/api/preferences",
            headers=customer(api),
            json={"action": "restore", "token": profile["token"]},
        ).status_code
        == 404
    )
