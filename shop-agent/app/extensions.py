"""Opt-in capabilities shared by shop chat and staff operations."""

from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .catalog import catalog
from .chat import session
from .db import cases, log, messages, one, payments, products, references, reviews, rows
from .local_media import image_vector, lock, offline
from .media import photo, preview
from .payments import checkout, reconcile
from .service import exchange, resolve_case


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Media(Input):
    kind: Literal["audio", "image"]
    data: str = Field(min_length=20, max_length=3750000)
    lang: Literal["ar", "en"] = "ar"
    consent: Literal[True]


class Exchange(Input):
    sku: str = Field(min_length=1, max_length=55)
    reason: str = Field(min_length=3, max_length=500)
    photo: str = Field(default="", max_length=3750000)


class Decision(Input):
    state: Literal["approved", "declined"]
    reply: str = Field(min_length=3, max_length=600)


class Review(Input):
    correct: bool = Field(strict=True)
    reason: str = Field(default="", max_length=300)


def extensions(app, db, cfg, credential, protected, Order):
    @app.post("/api/media/preview")
    def media(data: Media, key=credential):
        with db.engine.connect() as c:
            session(c, key)
            items = catalog(c)
            refs = (
                dict(
                    c.execute(
                        select(references.c.sku, references.c.vector).where(
                            references.c.model == cfg.local_visual
                        )
                    ).all()
                )
                if cfg.local_visual and data.kind == "image"
                else {}
            )
        if (
            cfg.local_speech
            and data.kind == "audio"
            or cfg.local_visual
            and data.kind == "image"
        ):
            return offline(cfg, data.kind, data.data, data.lang, items, refs)
        return preview(cfg, data.kind, data.data, data.lang, items)

    @app.post("/api/ops/references/{sku}", dependencies=protected)
    def reference(sku: str, data: Media):
        if not cfg.local_visual or data.kind != "image":
            raise HTTPException(422, "image unavailable")
        with lock:
            vector = image_vector(cfg.local_visual, data.data)
        with db.write() as c:
            if not one(
                c,
                select(products.c.sku)
                .where(products.c.sku == sku, products.c.active)
                .with_for_update(),
            ):
                raise HTTPException(404, "sku")
            c.execute(references.delete().where(references.c.sku == sku))
            c.execute(
                references.insert().values(
                    sku=sku, model=cfg.local_visual, vector=vector
                )
            )
            log(c, "visual.index", sku, "staff")
        return {"ok": True}

    @app.post("/api/orders/{number}/exchange")
    def request_exchange(number: str, data: Exchange, key=credential):
        with db.engine.connect() as c:
            session(c, key)
        image = photo(data.photo) if data.photo else ""
        with db.write() as c:
            result = exchange(
                c, session(c, key, True), number, data.sku, data.reason, image
            )
            return {"id": result["id"], "state": result["state"]}

    @app.get("/api/exchanges")
    def my_exchanges(key=credential):
        with db.engine.connect() as c:
            s = session(c, key)
            return rows(
                c,
                select(cases.c.number, cases.c.sku, cases.c.state, cases.c.reply).where(
                    cases.c.sid == s["id"]
                ),
            )

    @app.get("/api/ops/exchanges", dependencies=protected)
    def case_list():
        with db.engine.connect() as c:
            return rows(
                c,
                select(
                    *(col for col in cases.c if col.name != "photo"),
                    (cases.c.photo != "").label("attached"),
                )
                .order_by((cases.c.state == "open").desc(), cases.c.created.desc())
                .limit(150),
            )

    @app.get("/api/ops/exchanges/{id}/photo", dependencies=protected)
    def image(id: str):
        with db.engine.connect() as c:
            return {"image": c.scalar(select(cases.c.photo).where(cases.c.id == id))}

    @app.post("/api/ops/exchanges/{id}", dependencies=protected)
    def review_case(id: str, data: Decision):
        with db.write() as c:
            resolve_case(c, cfg, id, data.state, data.reply)
            return {"ok": True}

    @app.post("/api/ops/reviews/{seq}", dependencies=protected)
    def review(seq: int, data: Review):
        with db.write() as c:
            m = one(
                c,
                select(messages)
                .where(messages.c.seq == seq, messages.c.role == "assistant")
                .with_for_update(),
            )
            if not m:
                raise HTTPException(404, "message")
            if not data.correct and not data.reason:
                raise HTTPException(422, "reason")
            c.execute(reviews.delete().where(reviews.c.seq == seq))
            c.execute(reviews.insert().values(seq=seq, **data.model_dump()))
            log(c, "review", str(seq), "staff", correct=data.correct)
            return {"ok": True}

    @app.post("/api/payments")
    def payment(data: Order, key=credential):
        return checkout(db, cfg, key, data)

    @app.post("/hooks/payment")
    async def paid(req: Request):
        raw = await req.body()
        try:
            with db.write() as c:
                return {
                    "state": reconcile(
                        c, cfg, raw, req.headers.get("x-signature-256", "")
                    )
                }
        except IntegrityError as exc:
            raise HTTPException(409, "conflict") from exc

    @app.get("/api/ops/payment-review", dependencies=protected)
    def payment_review():
        with db.engine.connect() as c:
            return rows(
                c,
                select(
                    payments.c.id,
                    payments.c.created,
                    payments.c.state,
                    payments.c.quote,
                )
                .where(payments.c.state.in_(["opening", "pending", "review"]))
                .order_by(payments.c.created.desc())
                .limit(150),
            )
