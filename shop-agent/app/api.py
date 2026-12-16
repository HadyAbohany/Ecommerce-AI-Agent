import asyncio
import csv
import hmac
import json
import re
import time
from collections import Counter, defaultdict, deque
from contextlib import asynccontextmanager, suppress
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .carrier import install
from .catalog import catalog, parse_csv, replace, revision, validate_articles
from .channels import inbound, verify, worker
from .chat import (
    chat,
    history,
    notify,
    open_session,
    public_order,
    send,
    session,
    snapshot,
)
from .commerce import confirm, set_cart, transition
from .config import ROOT, Settings
from .customers import account, issue_ticket, receipts
from .customers import summary as archive_summary
from .db import (
    Database,
    audit,
    log,
    messages,
    now,
    one,
    orders,
    outbox,
    payments,
    reviews,
    rows,
    sessions,
    shop,
)
from .experience import Preferences, routes
from .extensions import extensions
from .payments import ACTIVE, sweeper
from .providers import resolve
from .retention import remember, reminder_worker, schedule
from .service import restocked
from .sources import fetch


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Start(Input):
    lang: Literal["ar", "en"] = "ar"
    ticket: str = Field(default="", max_length=100)


class CustomerAccess(Input):
    user_id: str = Field(default="", max_length=128)
    sample: Literal["", "returning", "new"] = ""
    lang: Literal["ar", "en"] = "ar"


class Message(Input):
    text: str = Field(min_length=1, max_length=1200)
    event: str = Field(min_length=8, max_length=120)


class Cart(Input):
    sku: str = Field(max_length=55)
    qty: int = Field(ge=0, le=50, strict=True)
    current: str | None = None


class Zone(Input):
    name: str = Field(max_length=60)


class Order(Input):
    quote: str = Field(max_length=64)
    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(pattern=r"^\+?[0-9]{8,15}$")
    address: str = Field(min_length=6, max_length=300)
    confirmed: Literal[True]


class Stage(Input):
    state: Literal["packing", "shipped", "delivered", "cancelled"]
    tracking: str = Field(default="", max_length=100)
    carrier: str = Field(default="", max_length=70)


class Reply(Input):
    action: Literal["reply", "resume", "claim"]
    text: str = Field(default="", max_length=900)


class Import(Input):
    source: Literal["csv", "docs", "woo", "shopify", "feed"]
    content: str = Field(default="", max_length=3_000_000)
    revision: int
    apply: bool = False
    fingerprint: str = ""


WEB = ROOT / "app/web"


def create_app(cfg=None):
    cfg = cfg or Settings()
    db = Database(cfg.db)

    @asynccontextmanager
    async def lifespan(app):
        db.init(cfg)
        task = (
            asyncio.create_task(worker(db, cfg))
            if cfg.hook_url or cfg.ig_id or cfg.wa_id
            else None
        )
        worker_payments = (
            asyncio.create_task(sweeper(db, cfg)) if cfg.payment_url else None
        )
        followups = asyncio.create_task(reminder_worker(db, cfg))
        yield
        followups.cancel()
        with suppress(asyncio.CancelledError):
            await followups
        if worker_payments:
            worker_payments.cancel()
            with suppress(asyncio.CancelledError):
                await worker_payments
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        db.engine.dispose()

    app = FastAPI(
        title="Shop assistant",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.db = db
    limits = defaultdict(deque)

    @app.middleware("http")
    async def guard(req: Request, call_next):
        if req.method == "POST":
            if not req.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"detail": "json"}, 415)
            if (
                not req.headers.get("content-length", "").isdigit()
                or int(req.headers["content-length"]) > 4_000_000
            ):
                return JSONResponse({"detail": "size"}, 413)
            if not req.url.path.startswith("/hooks/"):
                ip = req.client.host if req.client else "-"
                line = limits[ip]
                ts = time.monotonic()
                while line and line[0] < ts - 60:
                    line.popleft()
                if len(line) >= 80:
                    return JSONResponse({"detail": "limit"}, 429)
                line.append(ts)
                if len(limits) > 10000:
                    limits.clear()
        res = await call_next(req)
        origins = (
            " ".join(
                x
                for x in cfg.embed_sites.split()
                if re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", x)
            )
            if req.url.path == "/"
            else ""
        )
        res.headers.update(
            {
                "Content-Security-Policy": f"default-src 'self'; img-src 'self' https: data:; frame-ancestors 'self' {origins}; object-src 'none'; base-uri 'none'; form-action 'self'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            }
        )
        return res

    def token(authorization: str = Header("")):
        prefix, key = authorization[:7], authorization[7:]
        if prefix != "Bearer " or not 10 < len(key) < 256:
            raise HTTPException(401, "token")
        return key

    credential = Depends(token)

    def staff(key=credential):
        if not hmac.compare_digest(key.encode(), cfg.staff.encode()):
            raise HTTPException(403, "staff")

    protected = [Depends(staff)]

    extensions(app, db, cfg, credential, protected, Order)
    routes(app, db, cfg, credential, protected)
    install(app, db, cfg, credential)

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html")

    @app.get("/ops")
    def ops():
        return FileResponse(WEB / "ops.html")

    @app.get("/health")
    def health():
        with db.engine.connect() as c:
            c.execute(select(shop.c.id)).scalar_one()
        return {"ok": True}

    @app.get("/api/catalog")
    def products():
        with db.engine.connect() as c:
            return {
                "items": catalog(c),
                "brand": {"ar": cfg.brand_ar, "en": cfg.brand_en},
                "currency": cfg.currency,
                "shipping": cfg.shipping,
                "free_at": cfg.free_at,
                "zones": cfg.zones,
                "media": {
                    "local_audio": bool(cfg.local_speech),
                    "local_image": bool(cfg.local_visual),
                    "audio": bool(
                        cfg.local_speech or (cfg.media_url and cfg.speech_model)
                    ),
                    "image": bool(
                        cfg.local_visual or (cfg.media_url and cfg.vision_model)
                    ),
                },
                "hosted_payment": bool(cfg.payment_url),
                "carrier": bool(cfg.carrier_url),
            }

    @app.post("/api/session")
    def start(data: Start):
        with db.write() as c:
            return {"token": open_session(c, data.lang, data.ticket)}

    @app.post("/api/logout")
    def logout(key=credential):
        with db.write() as c:
            s = session(c, key, True)
            schedule(c, s, False)
            remember(c, s, Preferences(action="forget"))
            c.execute(
                sessions.update()
                .where(sessions.c.id == s["id"])
                .values(token=None, expires=0)
            )
        return {"ok": True}

    @app.get("/api/me")
    def me(after: int = 0, key=credential):
        with db.engine.connect() as c:
            return snapshot(c, session(c, key), after)

    @app.post("/api/ops/customer-ticket", dependencies=protected)
    def customer_ticket(data: CustomerAccess):
        if bool(data.user_id) == bool(data.sample):
            raise HTTPException(422, "Choose a verified user ID or one sample")
        with db.write() as c:
            return issue_ticket(c, data.user_id, data.sample, data.lang)

    @app.get("/api/ops/customer-archive", dependencies=protected)
    def customer_archive():
        with db.engine.connect() as c:
            return archive_summary(c)

    @app.post("/api/store/customer-ticket")
    def verified_customer(data: CustomerAccess, key=credential):
        if not cfg.customer_key or not hmac.compare_digest(
            key.encode(), cfg.customer_key.encode()
        ):
            raise HTTPException(403, "store")
        if not data.user_id or data.sample:
            raise HTTPException(422, "Verified user ID required")
        with db.write() as c:
            return issue_ticket(c, data.user_id, "", data.lang, actor="store")

    @app.get("/api/purchases")
    def purchases(key=credential):
        with db.engine.connect() as c:
            s = session(c, key)
            customer = account(c, s)
            if not customer:
                raise HTTPException(403, "customer sign-in required")
            return {"orders": receipts(c, customer)}

    @app.post("/api/chat")
    def conversation(data: Message, key=credential):
        chat(db, cfg, key, data.text, data.event)
        return me(0, key)

    @app.post("/api/cart")
    def cart(data: Cart, key=credential):
        with db.write() as c:
            s = session(c, key, True)
            if (s["quote"] or {}).get("id") != data.current:
                raise HTTPException(409, "changed")
            cart = s["cart"].copy()
            if not data.sku and not data.qty:
                cart = {}
            elif data.qty:
                cart[data.sku] = data.qty
            else:
                cart.pop(data.sku, None)
            q = set_cart(c, s, cfg, cart)
            if data.qty:
                log(c, "bag", data.sku, s["id"])
            return {"quote": q, "cart": cart}

    @app.post("/api/zone")
    def zone(data: Zone, key=credential):
        if data.name not in cfg.zones:
            raise HTTPException(422, "zone")
        with db.write() as c:
            s = session(c, key, True)
            s["context"]["zone"] = data.name
            return {"quote": set_cart(c, s, cfg, s["cart"])}

    @app.post("/api/orders")
    def checkout(data: Order, key=credential):
        with db.write() as c:
            s = session(c, key, True)
            o, made = confirm(
                c,
                s,
                cfg,
                data.quote,
                data.model_dump(include={"name", "phone", "address"}),
            )
            if made:
                notify(c, cfg, o)
            return public_order(o)

    @app.post("/api/orders/{number}/cancel")
    def cancel(number: str, key=credential):
        with db.write() as c:
            o, changed = transition(
                c, cfg, number, "cancelled", session(c, key, True)["id"]
            )
            if changed:
                notify(c, cfg, o)
            return public_order(o)

    @app.get("/api/ops", dependencies=protected)
    def dashboard():
        with db.engine.connect() as c:
            state = one(c, select(shop))
            recent = rows(
                c,
                select(
                    sessions.c.id,
                    sessions.c.channel,
                    sessions.c.human,
                    sessions.c.last_in,
                    select(messages.c.body)
                    .where(messages.c.sid == sessions.c.id)
                    .order_by(messages.c.seq.desc())
                    .limit(1)
                    .scalar_subquery()
                    .label("last"),
                )
                .where(sessions.c.last_in > 0)
                .order_by(sessions.c.human.desc(), sessions.c.last_in.desc())
                .limit(120),
            )
            sales = rows(c, select(orders).order_by(orders.c.created.desc()).limit(150))
            stamp = now() - 30 * 86400
            events = rows(
                c,
                select(audit.c.action, audit.c.subject, audit.c.created)
                .order_by(audit.c.created.desc())
                .limit(50),
            )
            activity = rows(
                c,
                select(messages.c.data, messages.c.role, messages.c.sid).where(
                    messages.c.created >= stamp
                ),
            )
            states = Counter(
                m["data"].get("kind") for m in activity if m["role"] == "assistant"
            )
            search = Counter(sku for m in activity for sku in m["data"].get("skus", []))
            stats = rows(
                c,
                select(orders.c.state, orders.c.quote).where(orders.c.created >= stamp),
            )
            queue = rows(
                c,
                select(outbox.c.id, outbox.c.target, outbox.c.status, outbox.c.attempts)
                .where(outbox.c.status != "sent")
                .limit(50),
            )
            scores = rows(
                c, select(reviews.c.correct).where(reviews.c.created >= stamp)
            )
            return {
                "sessions": recent,
                "orders": sales,
                "audit": events,
                "revision": state["revision"],
                "source": state["source"],
                "updated": state["updated"],
                "articles": state["knowledge"],
                "queue": queue,
                "ai": resolve(cfg).name
                if resolve(cfg)
                else ("Qwen" if cfg.local_dialogue else None),
                "channels": ["web"]
                + (["whatsapp"] if cfg.wa_id else [])
                + (["instagram"] if cfg.ig_id else []),
                "currency": cfg.currency,
                "metrics": {
                    "chats": len(
                        {m["sid"] for m in activity if m["role"] == "customer"}
                    ),
                    "messages": len(activity),
                    "human": states["handoff"],
                    "offers": dict(
                        Counter(
                            m["data"]["offer_type"]
                            for m in activity
                            if m["data"].get("offer_type")
                        )
                    ),
                    "accepted_offers": dict(
                        Counter(
                            m["data"]["accepted_offer"]
                            for m in activity
                            if m["data"].get("accepted_offer")
                        )
                    ),
                    "reminders": sum(bool(m["data"].get("reminder")) for m in activity),
                    "reviewed": len(scores),
                    "correct": sum(r["correct"] for r in scores),
                    "alternatives": sum(
                        bool(m["data"].get("alternative_for")) for m in activity
                    ),
                    "accepted": sum(
                        bool(m["data"].get("accepted_alternative")) for m in activity
                    ),
                    "objections": dict(
                        Counter(
                            m["data"]["objection"]
                            for m in activity
                            if m["data"].get("objection")
                        )
                    ),
                    "unknown": states["unanswered"],
                    "popular": search.most_common(5),
                    "received": len(stats),
                    "cancelled": sum(o["state"] == "cancelled" for o in stats),
                    "completed": sum(o["state"] == "delivered" for o in stats),
                    "delivered": sum(
                        o["quote"]["total"] for o in stats if o["state"] == "delivered"
                    ),
                },
            }

    @app.get("/api/ops/chat/{sid}", dependencies=protected)
    def thread(sid: str):
        with db.engine.connect() as c:
            thread = history(c, sid)
            notes = {
                r["seq"]: r
                for r in rows(
                    c,
                    select(reviews).where(
                        reviews.c.seq.in_([m["seq"] for m in thread])
                    ),
                )
            }
            for m in thread:
                m["review"] = notes.get(m["seq"])
            return thread

    @app.post("/api/ops/chat/{sid}", dependencies=protected)
    def reply(sid: str, data: Reply):
        with db.write() as c:
            s = one(c, select(sessions).where(sessions.c.id == sid).with_for_update())
            if not s:
                raise HTTPException(404, "missing")
            if data.action == "reply" and not data.text:
                raise HTTPException(422, "empty")
            if (
                s["channel"] != "web"
                and s["last_in"] < now() - 86400
                and data.action == "reply"
            ):
                raise HTTPException(409, "window")
            hand = data.action != "resume"
            c.execute(sessions.update().where(sessions.c.id == sid).values(human=hand))
            if data.action == "reply":
                send(c, cfg, s, "staff", data.text)
            else:
                labels = (
                    ("الموظف استلم المحادثة.", "A team member joined.")
                    if hand
                    else ("المساعد الآلي رجع للمحادثة.", "The assistant is back.")
                )
                send(c, cfg, s, "store", labels[s["lang"] == "en"])
            log(c, "staff." + data.action, sid, "staff")
            return {"ok": True}

    @app.post("/api/ops/orders/{number}", dependencies=protected)
    def stage(number: str, data: Stage):
        with db.write() as c:
            o, changed = transition(c, cfg, number, **data.model_dump())
            if changed:
                notify(c, cfg, o)
            return public_order(o)

    @app.post("/api/ops/import", dependencies=protected)
    def load(data: Import):
        from .chat import digest

        try:
            if data.source == "docs":
                records = validate_articles(json.loads(data.content))
            elif data.source == "csv":
                records = parse_csv(data.content)
            else:
                records = fetch(data.source, cfg)
            fingerprint = digest(json.dumps(records, sort_keys=True))
        except ValueError as exc:
            raise HTTPException(422, str(exc)[:160]) from None
        except (httpx.HTTPError, KeyError, TypeError, csv.Error, IndexError):
            raise HTTPException(
                502, "Check source configuration and connectivity"
            ) from None
        info = {"count": len(records), "fingerprint": fingerprint}
        with db.write() as c:
            revision(c, data.revision)
            if not data.apply:
                if data.source != "docs":
                    old = {p["sku"]: p for p in catalog(c)}
                    info.update(
                        removed=len(old.keys() - records.keys()),
                        new=len(records.keys() - old.keys()),
                        restocked=sum(
                            sku in old and r["stock"] > old[sku]["stock"]
                            for sku, r in records.items()
                        ),
                    )
                return info
            if data.fingerprint != fingerprint:
                raise HTTPException(409, "Preview changed")
            if data.source == "docs":
                c.execute(
                    shop.update().values(
                        knowledge=records, revision=shop.c.revision + 1
                    )
                )
                log(c, "knowledge", "main", "staff", count=len(records))
            else:
                if one(c, select(payments.c.id).where(payments.c.state.in_(ACTIVE))):
                    raise HTTPException(409, "active stock holds")
                replace(c, records, data.source, data.revision)
                restocked(c, cfg)
        return info

    @app.post("/hooks/fulfillment/{number}")
    def fulfillment(number: str, data: Stage, key=credential):
        if not cfg.status_key or not hmac.compare_digest(
            cfg.status_key.encode(), key.encode()
        ):
            raise HTTPException(403, "fulfillment")
        if data.state == "cancelled":
            raise HTTPException(403, "staff cancellation required")
        with db.write() as c:
            order, changed = transition(c, cfg, number, **data.model_dump())
            if changed:
                notify(c, cfg, order)
            return {"number": number, "state": order["state"]}

    @app.get("/hooks/meta")
    def challenge(req: Request):
        args = req.query_params
        if (
            not cfg.meta_verify
            or args.get("hub.mode") != "subscribe"
            or not hmac.compare_digest(
                args.get("hub.verify_token", "").encode(), cfg.meta_verify.encode()
            )
        ):
            raise HTTPException(403, "verify")
        return PlainTextResponse(args.get("hub.challenge", ""))

    @app.post("/hooks/meta")
    async def meta(req: Request):
        body = await req.body()
        verify(cfg, body, req.headers.get("x-hub-signature-256", ""))
        for peer, event, text in inbound(cfg, json.loads(body)):
            await run_in_threadpool(chat, db, cfg, "", text[:1200], event, peer)
        return {"ok": True}

    app.mount("/static", StaticFiles(directory=WEB), name="assets")
    return app
