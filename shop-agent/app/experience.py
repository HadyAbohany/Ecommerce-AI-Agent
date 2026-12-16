"""Merchant approvals and shopper-scoped settings."""

from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from .aftercare import change, intake
from .brand import Strict, Update, book, save
from .chat import session
from .db import lessons, log, one, returns, reviews, rows
from .retention import remember, schedule
from .retrieval import norm, redact


class Preferences(Strict):
    action: Literal["save", "restore", "forget"]
    consent: bool = Field(default=False, strict=True)
    size: str = Field(default="", max_length=40)
    interests: str = Field(default="", max_length=180)
    token: str = Field(default="", max_length=128)


class Reminder(Strict):
    enabled: bool = Field(strict=True)


class Suggestion(Strict):
    seq: int
    question: str = Field(min_length=3, max_length=250)
    answer: str = Field(min_length=3, max_length=750)


class Approval(Strict):
    state: Literal["approved", "revoked"]


class Return(Strict):
    sku: str = Field(min_length=1, max_length=55)
    qty: int = Field(ge=1, le=50, strict=True)
    reason: str = Field(min_length=3, max_length=500)
    unused: bool = Field(strict=True)


class Progress(Strict):
    state: Literal["authorized", "received", "refund_pending", "refunded", "declined"]
    reply: str = Field(min_length=3, max_length=400)
    reference: str = Field(default="", max_length=80)


def routes(app, db, cfg, credential, protected):
    @app.get("/api/ops/brand", dependencies=protected)
    def settings():
        with db.engine.connect() as c:
            return book(c)

    @app.post("/api/ops/brand", dependencies=protected)
    def publish(data: Update):
        with db.write() as c:
            return save(c, data)

    @app.post("/api/preferences")
    def memory(data: Preferences, key=credential):
        with db.write() as c:
            return remember(c, session(c, key, True), data)

    @app.post("/api/reminder")
    def reminder(data: Reminder, key=credential):
        with db.write() as c:
            return {"scheduled": schedule(c, session(c, key, True), data.enabled)}

    @app.post("/api/orders/{number}/returns")
    def request_return(number: str, data: Return, key=credential):
        with db.write() as c:
            r = intake(c, session(c, key, True), number, data)
            return {k: r[k] for k in ("id", "state", "amount")}

    @app.get("/api/returns")
    def mine(key=credential):
        with db.engine.connect() as c:
            s = session(c, key)
            return rows(
                c,
                select(
                    returns.c.number,
                    returns.c.sku,
                    returns.c.qty,
                    returns.c.state,
                    returns.c.amount,
                    returns.c.reply,
                ).where(returns.c.sid == s["id"]),
            )

    @app.get("/api/ops/returns", dependencies=protected)
    def all_returns():
        with db.engine.connect() as c:
            return rows(
                c, select(returns).order_by(returns.c.created.desc()).limit(150)
            )

    @app.post("/api/ops/returns/{id}", dependencies=protected)
    def handle(id: str, data: Progress):
        with db.write() as c:
            return change(c, cfg, id, data)

    @app.get("/api/ops/lessons", dependencies=protected)
    def corrections():
        with db.engine.connect() as c:
            return rows(
                c, select(lessons).order_by(lessons.c.created.desc()).limit(250)
            )

    @app.post("/api/ops/lessons", dependencies=protected)
    def propose(data: Suggestion):
        with db.write() as c:
            if not one(
                c,
                select(reviews).where(
                    reviews.c.seq == data.seq, reviews.c.correct.is_(False)
                ),
            ):
                raise HTTPException(409, "review first")
            if not norm(data.question) or any(
                redact(x) != x or "http" in x.lower()
                for x in (data.question, data.answer)
            ):
                raise HTTPException(422, "private data or link")
            key = c.execute(
                lessons.insert().values(
                    seq=data.seq,
                    question=norm(data.question),
                    answer=data.answer,
                    state="draft",
                )
            ).inserted_primary_key[0]
            log(c, "lesson.draft", key, "staff")
            return {"id": key}

    @app.post("/api/ops/lessons/{id}", dependencies=protected)
    def approve(id: str, data: Approval):
        with db.write() as c:
            from .catalog import revision

            revision(c)
            row = one(c, select(lessons).where(lessons.c.id == id))
            if not row:
                raise HTTPException(404, "missing")
            if data.state == "approved":
                if row["state"] != "draft":
                    raise HTTPException(409, "draft only")
                c.execute(
                    lessons.update()
                    .where(
                        lessons.c.question == row["question"],
                        lessons.c.state == "approved",
                    )
                    .values(state="revoked")
                )
            c.execute(
                lessons.update().where(lessons.c.id == id).values(state=data.state)
            )
            log(c, "lesson." + data.state, id, "staff")
            return {"ok": True}
