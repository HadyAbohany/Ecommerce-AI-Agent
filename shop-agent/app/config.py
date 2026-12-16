"""One isolated shop per deployment. No keys or credentials in the browser bundle."""

import json
import os
import secrets
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
env = os.getenv
LOCAL = ROOT / ".local"


def repository_folder():
    """Only auto-discover the sibling dataset in the combined checkout."""
    configured = env("REPOSITORY_DATA")
    if configured is not None:
        return ROOT / configured if configured.strip() else None
    if (ROOT.parent / "PROJECT_CONTEXT.md").is_file() and ROOT.name == "shop-agent":
        return ROOT.parent / "data"
    return None


def staff_secret():
    if key := env("STAFF_KEY"):
        if len(key) < 24:
            raise ValueError("STAFF_KEY must be at least 24 characters")
        return key
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    path = LOCAL / "staff.key"
    if not path.exists():
        with path.open("x") as file:
            path.chmod(0o600)
            file.write(secrets.token_urlsafe(32))
    return path.read_text().strip()


@dataclass(frozen=True)
class Settings:
    db: str = field(
        default_factory=lambda: env(
            "DATABASE_URL", f"sqlite:///{LOCAL / 'shop.sqlite3'}"
        )
    )
    staff: str = field(default_factory=staff_secret, repr=False)
    customer_key: str = field(default=env("CUSTOMER_LINK_KEY", ""), repr=False)
    brand_ar: str = env("STORE_AR", "نَغَم")
    brand_en: str = env("STORE_EN", "NAGHAM")
    currency: str = env("CURRENCY", "EGP")
    shipping: int = int(Decimal(env("SHIPPING", "50")) * 100)
    free_at: int = int(Decimal(env("FREE_FROM", "2000")) * 100)
    zones: dict[str, int] = field(
        default_factory=lambda: {
            k: int(Decimal(str(v)) * 100)
            for k, v in json.loads(env("SHIPPING_ZONES", "{}")).items()
        }
    )
    demo: bool = env("SEED_DEMO", "true").lower() == "true"
    repository_data: Path | None = field(default_factory=repository_folder)
    public_url: str = env("PUBLIC_URL", "").rstrip("/")
    embed_sites: str = env("EMBED_SITES", "")
    provider: str = env("AI_PROVIDER", "local").strip().lower()
    openai_key: str = field(default=env("OPENAI_API_KEY", ""), repr=False)
    openai_model: str = env("OPENAI_MODEL", "gpt-4.1-mini")
    ollama_url: str = env("OLLAMA_URL", "http://127.0.0.1:11434/v1")
    ollama_model: str = env("OLLAMA_MODEL", "qwen3:8b")
    custom_url: str = env("COMPATIBLE_URL", "")
    custom_model: str = env("COMPATIBLE_MODEL", "")
    custom_key: str = field(default=env("COMPATIBLE_KEY", ""), repr=False)
    gemini: str = field(default=env("GEMINI_API_KEY", ""), repr=False)
    embeddings: bool = env("SEMANTIC_POLICIES", "false").lower() == "true"
    local_speech: str = env("LOCAL_SPEECH", "")
    local_visual: str = env("LOCAL_VISUAL", "")
    local_dialogue: str = env("LOCAL_DIALOGUE", "")
    inference_python: str = env("INFERENCE_PYTHON", "")
    carrier_url: str = env("CARRIER_URL", "")
    carrier_key: str = field(default=env("CARRIER_KEY", ""), repr=False)
    media_url: str = env("MEDIA_URL", "").rstrip("/")
    media_key: str = field(default=env("MEDIA_KEY", ""), repr=False)
    vision_model: str = env("VISION_MODEL", "")
    speech_model: str = env("SPEECH_MODEL", "")
    payment_url: str = env("PAYMENT_URL", "").rstrip("/")
    payment_host: str = env("PAYMENT_HOST", "")
    payment_secret: str = field(default=env("PAYMENT_SECRET", ""), repr=False)
    status_key: str = field(default=env("FULFILLMENT_KEY", ""), repr=False)
    model: str = env("GEMINI_MODEL", "gemini-flash-latest")
    meta_secret: str = field(default=env("META_APP_SECRET", ""), repr=False)
    meta_verify: str = field(default=env("META_VERIFY_TOKEN", ""), repr=False)
    graph: str = env("META_VERSION", "")
    wa_id: str = env("WA_PHONE_ID", "")
    wa_token: str = field(default=env("WA_TOKEN", ""), repr=False)
    ig_id: str = env("IG_ACCOUNT_ID", "")
    ig_token: str = field(default=env("IG_TOKEN", ""), repr=False)
    hook_url: str = env("ORDER_WEBHOOK_URL", "")
    hook_key: str = field(default=env("ORDER_WEBHOOK_SECRET", ""), repr=False)

    def __post_init__(self):
        from .providers import validate

        validate(self)
        if self.customer_key and (
            len(self.customer_key) < 32 or self.customer_key == self.staff
        ):
            raise ValueError(
                "Use a separate CUSTOMER_LINK_KEY of at least 32 characters"
            )
        from urllib.parse import urlsplit

        if self.carrier_url and (
            not self.carrier_url.startswith("https://") or not self.carrier_key
        ):
            raise ValueError("Set CARRIER_KEY and HTTPS CARRIER_URL")
        if self.media_url:
            u = urlsplit(self.media_url)
            if (
                not u.hostname
                or u.username
                or u.query
                or u.fragment
                or not (
                    u.scheme == "https"
                    or (
                        u.scheme == "http"
                        and u.hostname in ("localhost", "127.0.0.1", "::1")
                    )
                )
            ):
                raise ValueError("Set MEDIA_URL to a secure provider or local endpoint")
        if self.payment_url and (
            not self.payment_url.startswith("https://")
            or len(self.payment_secret) < 32
            or not self.payment_host
            or not self.public_url.startswith("https://")
        ):
            raise ValueError(
                "Set HTTPS PAYMENT_URL and PUBLIC_URL, PAYMENT_HOST and a signing secret of at least 32 characters"
            )
        if (
            self.shipping < 0
            or any(
                not name.strip() or len(name) > 60 or fee < 0
                for name, fee in self.zones.items()
            )
            or self.free_at < 0
            or not self.currency.isalpha()
            or len(self.currency) != 3
        ):
            raise ValueError("Invalid fees or currency")
        if self.status_key and len(self.status_key) < 24:
            raise ValueError("FULFILLMENT_KEY must be at least 24 characters")
        if self.hook_url and (
            not self.hook_url.startswith("https://") or len(self.hook_key) < 24
        ):
            raise ValueError("Order webhooks require HTTPS and a signing secret")
        if self.wa_id or self.ig_id:
            if not all(
                (
                    self.meta_secret,
                    self.meta_verify,
                    self.graph,
                    self.public_url.startswith("https://"),
                )
            ):
                raise ValueError("Set Meta secrets, version and HTTPS PUBLIC_URL first")
            if (self.wa_id and not self.wa_token) or (self.ig_id and not self.ig_token):
                raise ValueError("Missing channel token")
