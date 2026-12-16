import secrets
from contextlib import contextmanager
from time import time

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
)
from sqlalchemy import Column as C

from .config import LOCAL


def uid():
    return secrets.token_urlsafe(18)


def now():
    return int(time())


meta = MetaData()


def pk():
    return C("id", String, primary_key=True, default=uid)


def ts():
    return C("created", Integer, nullable=False, default=now)


def owner():
    return C("sid", ForeignKey("shopsessions.id"), index=True, nullable=False)


shop = Table(
    "settings",
    meta,
    pk(),
    C("revision", Integer),
    C("updated", Integer),
    C("source", String),
    C("knowledge", JSON),
)
products = Table(
    "products",
    meta,
    C("sku", String, primary_key=True),
    C("price", Integer, nullable=False),
    C("stock", Integer, nullable=False),
    C("details", JSON, nullable=False),
    C("active", Boolean, default=True),
)
sessions = Table(
    "shopsessions",
    meta,
    pk(),
    ts(),
    C("channel", String),
    C("sender", String),
    C("token", String, unique=True),
    C("expires", Integer),
    C("last_in", Integer, default=0),
    C("lang", String),
    C("human", Boolean, default=False),
    C("cart", JSON, default=dict),
    C("context", JSON, default=dict),
    C("quote", JSON),
    UniqueConstraint("channel", "sender"),
)
messages = Table(
    "messages",
    meta,
    C("seq", Integer, primary_key=True),
    ts(),
    owner(),
    C("role", String),
    C("body", Text),
    C("data", JSON),
    C("event", String),
    UniqueConstraint("sid", "event"),
)
orders = Table(
    "orders",
    meta,
    pk(),
    owner(),
    ts(),
    C("number", String, unique=True),
    C("state", String),
    C("quote", JSON),
    C("delivery", JSON),
    C("tracking", String),
    C("carrier", String),
)
audit = Table(
    "audit",
    meta,
    pk(),
    ts(),
    C("action", String),
    C("subject", String),
    C("actor", String),
    C("detail", JSON),
)
outbox = Table(
    "outbox",
    meta,
    pk(),
    ts(),
    C("target", String),
    C("payload", JSON),
    C("attempts", Integer, default=0),
    C("due", Integer, default=now),
    C("status", String, default="ready"),
)
tickets = Table("tickets", meta, pk(), ts(), owner(), C("used", Boolean, default=False))


def log(c, action, subject, actor="system", **detail):
    c.execute(
        audit.insert().values(
            action=action, actor=actor, subject=subject, detail=detail
        )
    )


def one(c, stmt):
    row = c.execute(stmt).mappings().first()
    return dict(row) if row else None


def rows(c, stmt):
    return list(map(dict, c.execute(stmt).mappings()))


class Database:
    def __init__(self, url):
        LOCAL.mkdir(mode=0o700, exist_ok=True)
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        if self.engine.dialect.name == "sqlite":

            @event.listens_for(self.engine, "connect")
            def configure(raw, _):
                raw.execute("PRAGMA foreign_keys=ON")
                raw.execute("PRAGMA busy_timeout=10000")
                raw.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def write(self):
        with self.engine.begin() as c:
            if c.dialect.name == "sqlite":
                c.exec_driver_sql("BEGIN IMMEDIATE")
            yield c

    def init(self, config):
        import json

        from .catalog import parse_csv, replace, validate_articles
        from .config import ROOT

        meta.create_all(self.engine)
        with self.write() as c:
            if not one(c, select(shop)):
                docs, items, source = [], {}, "empty"
                if config.demo and config.repository_data:
                    from .repository import snapshot

                    items, docs = snapshot(config.repository_data)
                    source = "repository"
                elif config.demo:
                    docs = validate_articles(
                        json.loads((ROOT / "data/knowledge.json").read_text())
                    )
                    items = parse_csv((ROOT / "data/products.csv").read_text())
                    source = "demo"
                c.execute(
                    shop.insert().values(
                        id="main",
                        revision=0,
                        knowledge=docs,
                        source="empty",
                        updated=now(),
                    )
                )
                if items:
                    replace(c, items, source)
            # Existing repository demos gain the archive on upgrade. No reseed of
            # inventory, conversations, payments or fulfillment records.
            if config.demo and config.repository_data:
                source = c.scalar(select(shop.c.source).with_for_update())
                if source == "repository" and not c.scalar(
                    select(customers.c.id).limit(1)
                ):
                    from .customers import import_history

                    import_history(c, config.repository_data / "raw", config.currency)


# Additive tables keep existing shops and their order history intact.
customers = Table(
    "store_customers",
    meta,
    C("id", String, primary_key=True),
    C("category", String, nullable=False),
)
archive = Table(
    "purchase_archive",
    meta,
    C("id", String, primary_key=True),
    C("customer", ForeignKey("store_customers.id"), nullable=False, index=True),
    C("receipt", String, nullable=False),
    C("purchased", String, nullable=False),
    C("currency", String, nullable=False),
    C("item", JSON, nullable=False),
)
customer_sessions = Table(
    "customer_sessions",
    meta,
    C("sid", ForeignKey("shopsessions.id"), primary_key=True),
    C("customer", ForeignKey("store_customers.id"), nullable=False, index=True),
)
watches = Table(
    "stock_alerts",
    meta,
    pk(),
    ts(),
    owner(),
    C("sku", String),
    UniqueConstraint("sid", "sku"),
)
cases = Table(
    "exchanges",
    meta,
    pk(),
    ts(),
    owner(),
    C("number", String),
    C("sku", String),
    C("delivered", Integer),
    C("reason", Text),
    C("photo", Text),
    C("state", String),
    C("reply", Text),
    C("closed", Integer),
    C("reopened", Integer, default=0),
    UniqueConstraint("number", "sku"),
)
reviews = Table(
    "agent_reviews",
    meta,
    C("seq", ForeignKey("messages.seq"), primary_key=True),
    ts(),
    C("correct", Boolean),
    C("reason", Text),
)
payments = Table(
    "payment_sessions",
    meta,
    C("id", String, primary_key=True),
    ts(),
    owner(),
    C("quote", JSON),
    C("delivery", JSON),
    C("state", String, index=True),
    C("url", Text),
    C("reference", String, unique=True),
)

playbook = Table(
    "sales_playbook",
    meta,
    pk(),
    C("version", Integer, nullable=False),
    C("rules", JSON, nullable=False),
)
profiles = Table(
    "customer_preferences",
    meta,
    pk(),
    ts(),
    C("expires", Integer, nullable=False),
    C("size", String),
    C("interests", String),
)
reminders = Table(
    "cart_reminders",
    meta,
    pk(),
    ts(),
    owner(),
    C("due", Integer, index=True),
    C("quote_id", String, unique=True),
    C("state", String, index=True),
)
lessons = Table(
    "approved_answers",
    meta,
    pk(),
    ts(),
    C("seq", ForeignKey("messages.seq")),
    C("question", String),
    C("answer", Text),
    C("state", String),
)
returns = Table(
    "return_requests",
    meta,
    pk(),
    ts(),
    owner(),
    C("number", String),
    C("sku", String),
    C("qty", Integer),
    C("reason", Text),
    C("state", String),
    C("delivered", Integer),
    C("amount", Integer),
    C("reference", String),
    C("reply", String),
    UniqueConstraint("number", "sku"),
)
references = Table(
    "product_reference_vectors",
    meta,
    C("sku", String, primary_key=True),
    C("model", String),
    C("vector", JSON),
)
