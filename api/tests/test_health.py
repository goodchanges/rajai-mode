import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from httpx import ASGITransport, AsyncClient, MockTransport, Request, Response

from app.config import Settings, get_settings
from app.main import create_app
from app.models import User
from app.store import MemoryStore, get_store
from app.vexa_client import VexaClient


@asynccontextmanager
async def api_client(monkeypatch: pytest.MonkeyPatch, key: str) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(get_settings(), "API_KEY", key)
    app = create_app()
    app.dependency_overrides[get_store] = MemoryStore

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


async def test_startup_outage_keeps_diagnostics_available(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(MemoryStore, "list_meetings", AsyncMock(side_effect=TimeoutError("secret")))
    async with api_client(monkeypatch, "test-key") as client:
        assert (await client.get("/health")).status_code == 200
        assert "Startup meeting recovery incomplete" in caplog.text
        assert "secret" not in caplog.text


@pytest.mark.parametrize("key", ["", "test-key"])
async def test_deep_health_requires_configured_key(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    async with api_client(monkeypatch, key) as client:
        assert (await client.get("/health/deep")).status_code == 401
        assert (
            await client.get("/health/deep", headers={"X-API-Key": "invalid"})
        ).status_code == 401


@pytest.mark.parametrize("offline", [True, False])
async def test_deep_health_checks_are_independent_and_private(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, offline: bool
) -> None:
    settings = Settings(
        _env_file=None,
        API_KEY="test-key",
        VEXA_API_KEY="vexa-secret",
        VEXA_API_URL="http://vexa.test",
        STORE="dynamo",
        S3_BUCKET="media",
        BEDROCK_FAST_MODEL_ID="fast-model",
        RUN_SCHEDULER_POLLER=not offline,
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    store = MemoryStore()
    await store.put_user(User(push_subscriptions=[{"endpoint": "private-url"}]))

    requests = []

    def respond(request: Request) -> Response:
        requests.append((request.method, request.url.path, request.headers["X-API-Key"]))
        return (
            Response(503, text="private-url")
            if offline
            else Response(200, json={"running_bots": []})
        )

    aws = Mock()
    if offline:
        aws.converse.side_effect = TimeoutError("private-url")
    monkeypatch.setattr(
        "app.health.boto3.Session", Mock(return_value=Mock(client=Mock(return_value=aws)))
    )
    app = create_app(vexa_client=VexaClient(settings, transport=MockTransport(respond)))
    app.dependency_overrides[get_store] = lambda: store
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.get("/health/deep", headers={"X-API-Key": "test-key"})
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert requests == [("GET", "/bots/status", "vexa-secret")]
        assert response.json() == {
            "ok": not offline,
            "vexa": not offline,
            "dynamodb": True,
            "s3": True,
            "bedrock": not offline,
            "push_subscriptions": True,
            "run_scheduler_poller": not offline,
        }
        aws.head_bucket.assert_called_once_with(Bucket="media")
        aws.converse.assert_called_once()
        assert aws.converse.call_args.kwargs["modelId"] == "fast-model"
        assert aws.converse.call_args.kwargs["inferenceConfig"]["maxTokens"] == 1
        assert "private-url" not in response.text + caplog.text
        assert "vexa-secret" not in response.text + caplog.text
        assert (await client.get("/health")).json() == {"ok": True}
