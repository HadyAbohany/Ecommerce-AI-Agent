"""Versioned merchant settings and a bounded negotiation policy."""

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .db import log, now, one, playbook, products


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Link(Strict):
    base: str = Field(min_length=1, max_length=55)
    target: str = Field(min_length=1, max_length=55)
    mode: Literal["upgrade", "extra"]
    ar: str = Field(min_length=2, max_length=120)
    en: str = Field(min_length=2, max_length=120)


class Discount(Strict):
    sku: str = Field(min_length=1, max_length=55)
    percent: int = Field(ge=1, le=80, strict=True)
    floor: int = Field(ge=0, le=1000000000, strict=True)
    minimum: int = Field(ge=1, le=50, strict=True, default=1)


class Rules(Strict):
    tone: Literal["friendly", "concise", "consultative"] = "friendly"
    greeting_ar: str = Field(default="", max_length=160)
    greeting_en: str = Field(default="", max_length=160)
    links: list[Link] = Field(default_factory=list, max_length=300)
    discounts: list[Discount] = Field(default_factory=list, max_length=300)
    auto_return_days: int = Field(default=0, ge=0, le=60)
    auto_exchange_days: int = Field(default=0, ge=0, le=60)
    reminder_minutes: int = Field(default=60, ge=15, le=720)


class Update(Strict):
    version: int
    rules: Rules


def book(c):
    row = one(c, select(playbook))
    if row:
        return {"version": row["version"], "rules": row["rules"]}
    from .db import shop

    if c.scalar(select(shop.c.source)) == "demo":
        return {
            "version": 0,
            "rules": Rules(
                links=[
                    Link(
                        base="LITE",
                        target="AIR",
                        mode="upgrade",
                        ar="لو العزل أهم ليك، إير فيها عزل نشط وبطاريتها ٣٠ ساعة.",
                        en="Air has active noise cancellation and a 30-hour battery.",
                    ),
                    Link(
                        base="BUD",
                        target="PULSE",
                        mode="extra",
                        ar="ساعة بالس بتتابع نشاطك وقت التمرين.",
                        en="The Pulse watch tracks your activity while training.",
                    ),
                ]
            ).model_dump(),
        }
    return {"version": 0, "rules": Rules().model_dump()}


def save(c, data):
    from .catalog import revision

    revision(c)
    if book(c)["version"] != data.version:
        raise HTTPException(409, "settings changed")
    rules = data.rules
    prices = dict(
        c.execute(
            select(products.c.sku, products.c.price).where(products.c.active)
        ).all()
    )
    seen = set()
    for l in rules.links:
        if (
            l.base not in prices
            or l.target not in prices
            or l.base == l.target
            or (l.mode == "upgrade" and prices[l.target] <= prices[l.base])
            or (l.base, l.target) in seen
        ):
            raise HTTPException(422, "product relationship")
        seen.add((l.base, l.target))
    for d in rules.discounts:
        if d.sku not in prices or d.sku in seen or d.floor >= prices[d.sku]:
            raise HTTPException(422, "discount")
        seen.add(d.sku)
    values = {"version": data.version + 1, "rules": rules.model_dump()}
    c.execute(
        (
            playbook.update() if data.version else playbook.insert().values(id="main")
        ).values(**values)
    )
    log(c, "playbook.publish", "main", "staff", version=values["version"])
    return values


def allowance(c, grant, p, n):
    if not grant or p["sku"] != grant["sku"]:
        return 0
    b = book(c)
    d = next((d for d in b["rules"]["discounts"] if d["sku"] == p["sku"]), None)
    if (
        not d
        or grant["version"] != b["version"]
        or grant["expires"] <= now()
        or grant["price"] != p["price"]
        or n < d["minimum"]
    ):
        raise HTTPException(409, "discount expired")
    return n * min(
        grant["per_unit"],
        p["price"] * d["percent"] // 100,
        max(0, p["price"] - d["floor"]),
    )


def greet(cfg, rules, lang):
    if rules.get("greeting_" + lang):
        return rules["greeting_" + lang]
    if lang == "en":
        return f"Welcome to {cfg.brand_en}! What are you looking for today?"
    return {
        "friendly": f"أهلاً بيك في {cfg.brand_ar}! بتدور على إيه النهارده؟",
        "concise": f"أهلاً بيك في {cfg.brand_ar}. محتاج إيه؟",
        "consultative": f"أهلاً بيك في {cfg.brand_ar}. إيه أهم حاجة عايز المنتج يساعدك فيها؟",
    }[rules["tone"]]


def request_kind(t):
    if any(
        k in t
        for k in (
            "ترقيه",
            "موديل اعلي",
            "حاجه اعلي",
            "حاجه احسن",
            "افضل منها",
            "موديل افضل",
            "اعلي منها",
            "better version",
            "اختيار اعلي",
            "upgrade",
            "better model",
            "premium option",
        )
    ):
        return "upgrade"
    if any(
        k in t
        for k in (
            "يكملها",
            "يكمله",
            "حاجه معاها",
            "معاها ايه",
            "معاه ايه",
            "اكسسوارات",
            "منتج مكمل",
            "حاجه تكمل",
            "تنصحني بايه معاها",
            "يناسبها ايه",
            "اضيف ايه",
            "go with",
            "اضافه مناسبه",
            "accessories",
            "goes with",
            "add on",
            "extra item",
        )
    ):
        return "extra"
    return ""


def style(body, lang, rules):
    if lang != "ar" or rules["tone"] == "friendly":
        return body
    if rules["tone"] == "concise":
        return (
            body.replace("أرشّح لك ", "اختياري ليك ")
            .replace("هتستخدمه في إيه أكتر حاجة؟", "استخدامك الأساسي إيه؟")
            .replace("فاهم إن السعر فارق معاك.", "خلّينا نقارن السعر.")
        )
    return (
        body.replace("أرشّح لك ", "حسب اللي قلته لي، أنسب اختيار عندي ")
        .replace(
            "هتستخدمه في إيه أكتر حاجة؟",
            "إيه الموقف اللي هتحتاج المنتج فيه أغلب الوقت؟",
        )
        .replace("أضيف قطعة من ", "لو المواصفات دي مناسبة ليك، أضيف قطعة من ")
    )
