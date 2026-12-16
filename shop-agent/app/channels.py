"""Webhook verification and durable, at-least-once delivery queue."""

import asyncio
import hmac
import json
import logging

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .db import log, now, one, outbox


def verify(cfg, body, sig):
    if not cfg.meta_secret or not hmac.compare_digest(
        sig.encode(),
        (
            "sha256=" + hmac.digest(cfg.meta_secret.encode(), body, "sha256").hex()
        ).encode(),
    ):
        raise HTTPException(403, "signature")


def inbound(cfg, payload):
    for entry in payload.get("entry", []):
        if payload.get("object") == "whatsapp_business_account" and cfg.wa_id:
            for change in entry.get("changes", []):
                val = change.get("value", {})
                if val.get("metadata", {}).get("phone_number_id") != cfg.wa_id:
                    continue
                for m in val.get("messages", []):
                    yield (
                        ("whatsapp", m["from"]),
                        m["id"],
                        m.get("text", {}).get("body") or "موظف",
                    )
        if (
            payload.get("object") == "instagram"
            and cfg.ig_id
            and str(entry.get("id")) == cfg.ig_id
        ):
            for evt in entry.get("messaging", []):
                m = evt.get("message")
                if m and not m.get("is_echo") and evt["sender"]["id"] != cfg.ig_id:
                    yield (
                        ("instagram", evt["sender"]["id"]),
                        m["mid"],
                        m.get("text") or "موظف",
                    )


def deliver(cfg, job):
    p = job["payload"]
    target = job["target"]
    if target == "orders":
        raw = json.dumps(p, separators=(",", ":"), ensure_ascii=False).encode()
        sig = hmac.digest(cfg.hook_key.encode(), raw, "sha256").hex()
        r = httpx.post(
            cfg.hook_url,
            content=raw,
            headers={
                "Content-Type": "application/json",
                "Idempotency-Key": job["id"],
                "X-Signature-256": "sha256=" + sig,
            },
            timeout=8,
        )
    else:
        if p["until"] <= now():
            return "expired"
        if target == "whatsapp":
            url = f"https://graph.facebook.com/{cfg.graph}/{cfg.wa_id}/messages"
            data = {
                "messaging_product": "whatsapp",
                "to": p["to"],
                "type": "text",
                "text": {"body": p["body"]},
            }
            token = cfg.wa_token
        else:
            url = f"https://graph.instagram.com/{cfg.graph}/{cfg.ig_id}/messages"
            data = {"recipient": {"id": p["to"]}, "message": {"text": p["body"]}}
            token = cfg.ig_token
        r = httpx.post(
            url, json=data, headers={"Authorization": f"Bearer {token}"}, timeout=8
        )
    r.raise_for_status()
    return "sent"


def drain_one(db, cfg):
    with db.write() as c:
        job = one(
            c,
            select(outbox)
            .where(outbox.c.status.in_(["ready", "sending"]), outbox.c.due <= now())
            .order_by(outbox.c.created)
            .limit(1)
            .with_for_update(skip_locked=True),
        )
        if not job:
            return False
        cond = outbox.c.id == job["id"]
        n = job["attempts"] + 1
        c.execute(
            outbox.update()
            .where(cond)
            .values(status="sending", due=now() + 90, attempts=n)
        )
    try:
        result = deliver(cfg, job)
    except httpx.HTTPError:
        result = "failed" if n >= 5 else "ready"
    with db.write() as c:
        c.execute(
            outbox.update()
            .where(cond)
            .values(status=result, due=now() + min(600, 5 * 2**n))
        )
        log(c, "delivery." + result, job["id"], channel=job["target"])
    return True


async def worker(db, cfg):
    while True:
        try:
            if await asyncio.to_thread(drain_one, db, cfg):
                continue
        except SQLAlchemyError:
            logging.getLogger(__name__).error("Delivery queue unavailable")
        await asyncio.sleep(2)
