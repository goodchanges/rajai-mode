import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import create_app


@asynccontextmanager
async def api_client(monkeypatch: pytest.MonkeyPatch, key: str) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(get_settings(), "API_KEY", key)
    app = create_app()

    @app.get("/protected")
    async def protected() -> dict[str, bool]:
        return {"ok": True}

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


async def test_health_is_public(monkeypatch: pytest.MonkeyPatch) -> None:
    async with api_client(monkeypatch, "test-key") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"ok": True}


async def test_protected_route_requires_correct_key(monkeypatch: pytest.MonkeyPatch) -> None:
    async with api_client(monkeypatch, "test-key") as client:
        missing = await client.get("/protected")
        wrong = await client.get("/protected", headers={"X-API-Key": "wrong"})
        correct = await client.get("/protected", headers={"X-API-Key": "test-key"})
        assert missing.status_code == 401
        assert wrong.status_code == 401
        assert correct.status_code == 200


async def test_empty_key_warns_once_at_startup(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.main")
    async with api_client(monkeypatch, "") as client:
        assert len(caplog.records) == 1
        assert "API_KEY" in caplog.records[0].message
        assert (await client.get("/protected")).status_code == 200
        assert (await client.get("/protected", headers={"X-API-Key": "unused"})).status_code == 200
        assert len(caplog.records) == 1
