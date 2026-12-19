import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app import main
from app.config import Settings
from app.models import Meeting, MeetingStatus, TranscriptLine
from app.store.memory import MemoryStore
from app.vexa_client import VexaClient

NATIVE_ID = "1234567890123"
MEETING_URL = f"https://teams.live.com/meet/{NATIVE_ID}?p=link-code"
FINAL = {
    "segment_id": "last",
    "text": "Last point.",
    "start": 1_800_000_000.5,
    "end": 1_800_000_001.5,
    "completed": True,
}


class TeamsRoom:
    def __init__(self) -> None:
        self.store = MemoryStore()
        self.check = AsyncMock(return_value=[])
        self.meeting_id = ""
        self.status = "active"
        self.starts = self.deletes = 0
        self.fail_start = self.fail_stop = self.fail_poll = False
        self.stopping_polls = 0
        self.existing_bot = False

    @property
    def path(self) -> str:
        return f"/meetings/{self.meeting_id}"

    async def respond(self, request: httpx.Request) -> httpx.Response:
        route = request.method, request.url.path
        if route == ("POST", "/bots"):
            self.starts += 1
            meeting = await self.store.get_meeting(self.meeting_id)
            assert meeting is not None and meeting.status == "joining"
            payload = json.loads(request.content)
            assert payload["meeting_url"] == MEETING_URL
            assert payload["bot_name"] == "Ayush Kumar - AI notetaker"
            await asyncio.sleep(0)  # Let a competing start run while the request is in flight.
            if self.fail_start:
                return httpx.Response(503)
            if self.existing_bot:
                return httpx.Response(
                    409, json={"detail": f"An active meeting already exists for teams/{NATIVE_ID}"}
                )
            return httpx.Response(
                201,
                json={"platform": "teams", "native_meeting_id": NATIVE_ID, "status": "requested"},
            )
        if route == ("DELETE", f"/bots/teams/{NATIVE_ID}"):
            self.deletes += 1
            if self.fail_stop:
                return httpx.Response(503)
            self.status = "completed"
            return httpx.Response(200, json={"status": "stopping"})
        assert route == ("GET", f"/transcripts/teams/{NATIVE_ID}")
        if self.fail_poll:
            return httpx.Response(500)
        if self.deletes and self.stopping_polls:
            self.stopping_polls -= 1
            draft = dict(FINAL, text="Still speaking", completed=False)
            return httpx.Response(200, json={"status": "stopping", "segments": [draft]})
        segments = [FINAL] if self.status == "completed" else []
        return httpx.Response(200, json={"status": self.status, "segments": segments})

    async def wait_for(self, status: MeetingStatus) -> Meeting:
        async with asyncio.timeout(3):
            while True:
                meeting = await self.store.get_meeting(self.meeting_id)
                if meeting is not None and meeting.status == status:
                    return meeting
                await asyncio.sleep(0.01)


@pytest.fixture
def room() -> TeamsRoom:
    return TeamsRoom()


@pytest.fixture
async def client(
    room: TeamsRoom, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        _env_file=None,
        STORE="memory",
        API_KEY="test-key",
        VEXA_API_URL="http://vexa.test",
        VEXA_API_KEY="test-vexa-key",
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "AiChecker", Mock(return_value=Mock(check=room.check)))
    vexa = VexaClient(settings, transport=httpx.MockTransport(room.respond))
    app = main.create_app(vexa_client=vexa)
    app.dependency_overrides[main.get_store] = lambda: room.store
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": "test-key"},
        ) as http,
    ):
        response = await http.post(
            "/meetings",
            json={
                "display_name": "[Ayush]  (Kumar)",
                "bot_name": "Impostor - AI notetaker",
                "meeting_url": MEETING_URL,
                "source_kind": "live",
            },
        )
        assert response.status_code == 201
        room.meeting_id = response.json()["meeting_id"]
        yield http


@pytest.mark.parametrize("action", ["im-in", "stop"])
async def test_live_start_and_idempotent_leave(
    client: httpx.AsyncClient, room: TeamsRoom, action: str
) -> None:
    starts = await asyncio.gather(*(client.post(f"{room.path}/start") for _ in range(2)))
    accepted, conflict = sorted(starts, key=lambda response: response.status_code)
    assert accepted.status_code == 202 and accepted.json() == {"status": "joining"}
    assert conflict.status_code == 409 and room.starts == 1
    live = await room.wait_for("live")
    assert (live.platform, live.native_meeting_id) == ("teams", NATIVE_ID)
    assert live.vexa_status == "active" and live.joined_at is None
    room.check.assert_not_awaited()

    response = await client.post(f"{room.path}/{action}")
    assert response.status_code == 200 and response.json() == {"status": "ended"}
    assert main.get_runner(room.meeting_id) is None
    ended = await room.wait_for("ended")
    assert (ended.joined_at is not None) == (action == "im-in")
    repeated = await client.post(f"{room.path}/{action}")
    assert repeated.status_code == 200 and repeated.json() == {"status": "ended"}
    assert room.deletes == 1
    assert (await room.wait_for("ended")).joined_at == ended.joined_at

    # Vexa only exposes the short final line after DELETE, before any periodic AI check.
    lines = await room.store.get_transcript(room.meeting_id)
    assert ended.t0 == FINAL["start"]
    assert [(line.text, line.start_s, line.end_s) for line in lines] == [(FINAL["text"], 0, 1)]
    room.check.assert_awaited_once()
    assert room.check.await_args.kwargs["window"] == lines


async def test_spawn_failure_persists_error_without_runner(
    client: httpx.AsyncClient, room: TeamsRoom
) -> None:
    room.fail_start = True
    response = await client.post(f"{room.path}/start")
    assert response.status_code == 502
    failed = await room.wait_for("failed")
    assert failed.error == response.json()["detail"]
    assert "speech-to-text" in failed.error
    assert main.get_runner(room.meeting_id) is None


async def test_failed_bot_stays_failed(client: httpx.AsyncClient, room: TeamsRoom) -> None:
    room.status = "failed"
    assert (await client.post(f"{room.path}/start")).status_code == 202
    failed = await room.wait_for("failed")
    assert failed.vexa_status == "failed" and failed.joined_at is None


async def test_failed_delete_can_be_retried(client: httpx.AsyncClient, room: TeamsRoom) -> None:
    assert (await client.post(f"{room.path}/start")).status_code == 202
    await room.wait_for("live")
    room.fail_stop = True
    assert (await client.post(f"{room.path}/stop")).status_code == 502
    room.fail_stop = False
    retry = await client.post(f"{room.path}/stop")
    assert retry.status_code == 200 and retry.json() == {"status": "ended"}
    assert room.deletes == 2


async def test_resume_existing_bot_uses_saved_clock_and_sequence(
    client: httpx.AsyncClient, room: TeamsRoom
) -> None:
    room.existing_bot = True
    await room.store.update_meeting(
        room.meeting_id,
        status="live",
        platform="teams",
        native_meeting_id=NATIVE_ID,
        t0=FINAL["start"] - 10,
    )
    prior = TranscriptLine(
        meeting_id=room.meeting_id, seq=0, text="Earlier", start_s=0, end_s=1, segment_id="first"
    )
    await room.store.append_transcript_lines([prior])
    assert (await client.post(f"{room.path}/start")).status_code == 202
    await room.wait_for("live")
    assert (await client.post(f"{room.path}/stop")).json() == {"status": "ended"}
    first, last = await room.store.get_transcript(room.meeting_id)
    assert first == prior
    assert (last.seq, last.start_s, last.end_s) == (1, 10, 11)
    assert room.starts == room.deletes == 1


async def test_history_read_failure_releases_bot(
    client: httpx.AsyncClient, room: TeamsRoom, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(room.store, "list_alerts", AsyncMock(side_effect=RuntimeError("offline")))
    assert (await client.post(f"{room.path}/start")).status_code == 202
    assert (await room.wait_for("failed")).error == "offline"
    assert room.deletes == 1


async def test_lobby_and_single_live_bot(client: httpx.AsyncClient, room: TeamsRoom) -> None:
    room.status = "awaiting_admission"
    assert (await client.post(f"{room.path}/start")).status_code == 202
    async with asyncio.timeout(2):
        while (await client.get(room.path)).json()["vexa_status"] != "awaiting_admission":
            await asyncio.sleep(0.01)
    assert (await client.get(room.path)).json()["status"] == "joining"

    another = await client.post(
        "/meetings", json={"meeting_url": MEETING_URL, "display_name": "Sam"}
    )
    other_id = another.json()["meeting_id"]
    assert (await client.post(f"/meetings/{other_id}/start")).status_code == 409
    assert room.starts == 1
    assert (await client.post(f"{room.path}/stop")).json() == {"status": "ended"}
    assert room.deletes == 1


@pytest.mark.parametrize("delayed", [True, False])
async def test_delete_waits_briefly_for_finalization(
    client: httpx.AsyncClient, room: TeamsRoom, monkeypatch: pytest.MonkeyPatch, delayed: bool
) -> None:
    room.stopping_polls = 1 if delayed else 100
    if not delayed:
        monkeypatch.setattr("app.sources.vexa_live.STOP_GRACE_S", 0.01)
    assert (await client.post(f"{room.path}/start")).status_code == 202
    await room.wait_for("live")
    async with asyncio.timeout(2):
        assert (await client.post(f"{room.path}/im-in")).json() == {"status": "ended"}
    lines = await room.store.get_transcript(room.meeting_id)
    if delayed:
        assert [line.text for line in lines] == [FINAL["text"]]
        assert (await room.wait_for("ended")).vexa_status == "completed"
    else:
        assert lines == []  # Even on timeout, a draft must never enter the transcript.
    assert room.deletes == 1


async def test_shutdown_releases_live_bot(client: httpx.AsyncClient, room: TeamsRoom) -> None:
    assert (await client.post(f"{room.path}/start")).status_code == 202
    await room.wait_for("live")
    await main.stop_all_runners()
    assert room.deletes == 1
    assert (await room.wait_for("ended")).joined_at is None


async def test_poll_error_releases_live_bot(client: httpx.AsyncClient, room: TeamsRoom) -> None:
    room.fail_poll = True
    assert (await client.post(f"{room.path}/start")).status_code == 202
    failed = await room.wait_for("failed")
    assert failed.error and "500" in failed.error
    assert room.deletes == 1
