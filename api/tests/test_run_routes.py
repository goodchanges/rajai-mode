import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from httpx import ASGITransport, AsyncClient

from app import bedrock, main
from app.config import Settings
from app.models import Meeting, WakeDecision
from app.store.memory import MemoryStore


@pytest.fixture
async def store(tmp_path: Path) -> MemoryStore:
    (tmp_path / "demo.transcript.json").write_text(
        '{"lines":[{"speaker":"Sam","text":"Ready?","start_s":58,"end_s":60}]}',
        encoding="utf-8",
    )
    store = MemoryStore()
    await store.create_meeting(
        Meeting(
            meeting_id="m", display_name="Sam", source_kind="replay_transcript", replay_name="demo"
        )
    )
    return store


@pytest.fixture
def converse(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    fake = AsyncMock(
        return_value={
            "tldr": "Sam checked readiness.",
            "decisions": [],
            "tasks_for_you": [],
            "questions_for_you": [],
            "deadlines": [],
            "highlights": [],
        }
    )
    monkeypatch.setattr(bedrock, "converse_tool", fake)
    return fake


@pytest.fixture
async def client(
    tmp_path: Path, store: MemoryStore, monkeypatch: pytest.MonkeyPatch, converse: AsyncMock
) -> AsyncIterator[AsyncClient]:
    settings = Settings(API_KEY="test-key", FIXTURES_DIR=tmp_path, STORE="memory")
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    checker = Mock(check=AsyncMock(return_value=[]))
    monkeypatch.setattr(main, "AiChecker", Mock(return_value=checker))
    app = main.create_app()
    app.dependency_overrides[main.get_store] = lambda: store
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        http.headers["X-API-Key"] = "test-key"
        yield http


async def test_start_zero_speed_runs_to_completion(
    client: AsyncClient, converse: AsyncMock
) -> None:
    response = await client.post("/meetings/m/start?speed=0")
    assert response.status_code == 202
    assert response.json() == {"status": "live"}
    async with asyncio.timeout(3):
        while main.get_runner("m") is not None:
            await asyncio.sleep(0.01)
    saved = (await client.get("/meetings/m")).json()
    assert saved["status"] == "ended" and saved["summary_error"] is None
    assert saved["summary"] == converse.return_value
    duplicate = await client.post("/meetings/m/start?speed=0")
    assert duplicate.json() == {"status": "ended"}
    assert main.get_runner("m") is None
    converse.assert_awaited_once()
    lines = (await client.get("/meetings/m/transcript")).json()
    assert [line["text"] for line in lines] == ["Ready?"]


async def test_concurrent_start_and_stop(client: AsyncClient) -> None:
    starts = await asyncio.gather(*(client.post("/meetings/m/start") for _ in range(2)))
    assert all(
        response.status_code == 202 and response.json() == {"status": "live"} for response in starts
    )
    async with asyncio.timeout(3):
        response = await client.post("/meetings/m/stop")
    assert response.status_code == 200
    assert response.json() == {"status": "ended"}
    assert main.get_runner("m") is None
    assert (await client.post("/meetings/m/stop")).json() == {"status": "ended"}
    assert (await client.get("/meetings/m/transcript")).json() == []


async def test_summary_failure_then_regeneration(
    client: AsyncClient, converse: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    path = "/meetings/m/summary"
    assert (await client.post(path)).status_code == 409
    converse.assert_not_awaited()
    converse.side_effect = RuntimeError("private transcript")
    assert (await client.post("/meetings/m/start?speed=0")).status_code == 202
    async with asyncio.timeout(3):
        while main.get_runner("m") is not None:
            await asyncio.sleep(0.01)
    failed = (await client.get("/meetings/m")).json()
    assert failed["status"] == "ended" and failed["ended_at"] and failed["error"] is None
    assert failed["summary"] is None and "RuntimeError" in failed["summary_error"]

    converse.side_effect = None
    response = await client.post(path)
    assert response.status_code == 200 and response.json() == converse.return_value
    saved = (await client.get("/meetings/m")).json()
    assert saved["summary"] == response.json() and saved["summary_error"] is None
    assert saved["ended_at"] == failed["ended_at"]

    converse.side_effect = RuntimeError("private transcript")
    error = await client.post(path)
    assert error.status_code == 502
    retried = (await client.get("/meetings/m")).json()
    assert retried["status"] == "ended" and retried["summary"] == saved["summary"]
    assert error.json()["detail"] == retried["summary_error"] == failed["summary_error"]
    assert "private transcript" not in error.text + caplog.text


@pytest.mark.parametrize("action", ["start", "stop", "im-in", "summary"])
async def test_api_key_and_ownership(client: AsyncClient, store: MemoryStore, action: str) -> None:
    assert (await client.post(f"/meetings/missing/{action}")).status_code == 404
    await store.update_meeting("m", user_id="other")
    assert (await client.post(f"/meetings/m/{action}")).status_code == 404
    del client.headers["X-API-Key"]
    assert (await client.post(f"/meetings/m/{action}")).status_code == 401


async def test_missing_live_url_and_unsupported_audio(
    client: AsyncClient, store: MemoryStore
) -> None:
    await store.update_meeting("m", source_kind="live")
    assert (await client.post("/meetings/m/start")).status_code == 400
    await store.update_meeting("m", source_kind="replay_audio")
    response = await client.post("/meetings/m/start")
    assert response.status_code == 400
    assert response.json()["detail"] == "Audio replay is not supported; use replay_transcript"


@pytest.mark.parametrize(
    "name, status",
    [(None, 400), ("../demo", 400), (r"..\demo", 400), ("missing", 404)],
)
async def test_invalid_replay(
    client: AsyncClient, store: MemoryStore, name: str | None, status: int
) -> None:
    await store.update_meeting("m", replay_name=name)
    assert (await client.post("/meetings/m/start")).status_code == status
    assert main.get_runner("m") is None


async def test_start_dispatches_and_alert_detail(
    client: AsyncClient, store: MemoryStore, monkeypatch: pytest.MonkeyPatch, converse: AsyncMock
) -> None:
    meeting_url = "https://meet.google.com/abc-defg-hij"
    await store.update_meeting("m", meeting_url=meeting_url, passcode="private")
    decision = WakeDecision(
        wake=True, level="call", rule="Ask me", reason="Someone asked.", quote="Ready?"
    )
    checker = Mock(check=AsyncMock(return_value=[decision]))
    monkeypatch.setattr(main, "AiChecker", Mock(return_value=checker))
    audio = AsyncMock(return_value="alerts/m/voice.mp3")
    sign = AsyncMock(return_value="https://audio.test/temporary")
    monkeypatch.setattr(main.polly, "save_alert_audio", audio)
    monkeypatch.setattr(main.polly, "presigned_audio_url", sign)
    assert (await client.post("/meetings/m/start?speed=0")).status_code == 202
    async with asyncio.timeout(3):
        while main.get_runner("m") is not None:
            await asyncio.sleep(0.01)

    (alert,) = await store.list_alerts("m")
    prompt = converse.await_args.args[2][0]["content"][0]["text"]
    assert '"level": "call"' in prompt and '"quote": "Ready?"' in prompt
    audio.assert_awaited_once_with("m", alert.alert_id, "Sam, Someone asked. Join now.")
    path = f"/meetings/m/alerts/{alert.alert_id}"
    response = await client.get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        **alert.model_dump(mode="json"),
        "meeting_url": meeting_url,
        "display_name": "Sam",
        "audio_url": "https://audio.test/temporary",
    }
    sign.assert_awaited_once_with("alerts/m/voice.mp3")
    assert (await client.get("/meetings/m/alerts/unknown")).status_code == 404
    await store.update_alert("m", alert.alert_id, audio_key=None)
    assert (await client.get(path)).json()["audio_url"] is None
    sign.assert_awaited_once()
    await store.update_meeting("m", user_id="other")
    assert (await client.get(path)).status_code == 404
    del client.headers["X-API-Key"]
    assert (await client.get(path)).status_code == 401


@pytest.mark.parametrize("speed", ["-1", "inf", "nan"])
async def test_invalid_speed(client: AsyncClient, speed: str) -> None:
    assert (await client.post("/meetings/m/start", params={"speed": speed})).status_code == 422
    assert main.get_runner("m") is None
