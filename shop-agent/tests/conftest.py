from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api import Settings, create_app
from app.config import ROOT, repository_folder


@pytest.fixture
def cfg(tmp_path):
    return shop_settings(tmp_path)


def shop_settings(tmp_path):
    return Settings(
        db="sqlite:///" + str(tmp_path / "test.sqlite"),
        staff="x" * 32,
        customer_key="",
        gemini="",
        provider="auto",
        openai_key="",
        embeddings=False,
        demo=True,
        repository_data=None,
        zones={},
        payment_url="",
        media_url="",
        local_speech="",
        local_visual="",
        local_dialogue="",
        carrier_url="",
        currency="EGP",
        shipping=5000,
        free_at=200000,
        meta_secret="secret",
        meta_verify="challenge",
        graph="vtest",
        wa_id="shop",
        wa_token="token",
        ig_id="insta",
        ig_token="token",
        public_url="https://example.org",
        hook_url="https://example.org/events",
        hook_key="z" * 32,
    )


@pytest.fixture
def api(cfg):
    async def idle(*args):
        return None

    with patch("app.api.worker", idle), TestClient(create_app(cfg)) as a:
        yield a


@pytest.fixture(scope="module")
def repo_data():
    folder = repository_folder() or ROOT.parent / "data"
    if not (folder / "raw/products.csv").exists():
        if (ROOT.parent / "PROJECT_CONTEXT.md").is_file():
            pytest.fail("The repository dataset is missing")
        pytest.skip("Standalone checkout without the repository dataset")
    return folder
