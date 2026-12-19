import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from functools import partial
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app import bedrock, main
from app.config import Settings
from app.models import Meeting, MeetingStatus, TranscriptLine
from app.store.base import Store
from app.store.memory import MemoryStore
from app.vexa_client import VexaClient, VexaError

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
        self.fail_start = self.fail_poll = False
        self.segment_ready = False
        self.delete_code: int | None = 200
        self.final_code: int | None = 200
        self.final_polls = 0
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
            if self.delete_code is None:
                raise httpx.ConnectError("Vexa unavailable")
            if self.delete_code != 200:
                return httpx.Response(self.delete_code)
            self.status = "completed"
            return httpx.Response(200, json={"status": "stopping"})
        assert route == ("GET", f"/transcripts/teams/{NATIVE_ID}")
        if self.deletes:
            self.final_polls += 1
            if self.final_code is None:
                raise httpx.ConnectError("Vexa unavailable")
            if self.final_code != 200:
                return httpx.Response(self.final_code)
        if self.fail_poll:
            return httpx.Response(500)
        if self.deletes and self.stopping_polls:
            self.stopping_polls -= 1
            draft = dict(FINAL, text="Still speaking", completed=False)
            return httpx.Response(200, json={"status": "stopping", "segments": [draft]})
        segments = [FINAL] if self.segment_ready or self.status == "completed" else []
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
    monkeypatch.setattr(
        bedrock,
        "converse_tool",
        AsyncMock(
            return_value={
                "tldr": "Meeting recap.",
                "decisions": [],
                "tasks_for_you": [],
                "questions_for_you": [],
                "deadlines": [],
                "highlights": [],
            }
        ),
    )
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
    assert all(response.status_code == 202 for response in starts)
    assert all(response.json()["status"] in {"joining", "live"} for response in starts)
    assert room.starts == 1
    live = await room.wait_for("live")
    assert (live.platform, live.native_meeting_id) == ("teams", NATIVE_ID)
    assert live.vexa_status == "active" and live.joined_at is None
    room.check.assert_not_awaited()

    # On a healthy leave Vexa exposes the last line only after DELETE.
    await assert_leave_once(client, room, action)


async def assert_leave_once(client: httpx.AsyncClient, room: TeamsRoom, action: str) -> None:
    response = await client.post(f"{room.path}/{action}")
    assert response.status_code == 200 and response.json() == {"status": "ended"}
    assert main.get_runner(room.meeting_id) is None
    ended = await room.wait_for("ended")
    assert ended.error is None and ended.ended_at is not None
    assert ended.summary and ended.summary["tldr"] == "Meeting recap."
    assert (ended.joined_at is not None) == (action == "im-in")
    repeated = await client.post(f"{room.path}/{action}")
    assert repeated.status_code == 200 and repeated.json() == {"status": "ended"}
    assert room.deletes == 1
    assert (await room.wait_for("ended")).joined_at == ended.joined_at

    # One second of speech cannot trigger a periodic check. It must be checked on exit.
    lines = await room.store.get_transcript(room.meeting_id)
    assert ended.t0 == FINAL["start"]
    assert [(line.text, line.start_s, line.end_s) for line in lines] == [(FINAL["text"], 0, 1)]
    room.check.assert_awaited_once()
    assert room.check.await_args.kwargs["window"] == lines


async def test_im_in_twice_during_finalization_is_harmless(
    client: httpx.AsyncClient, room: TeamsRoom
) -> None:
    room.stopping_polls = 1  # Keep the first request in flight while Vexa finishes.
    assert (await client.post(f"{room.path}/start")).status_code == 202
    await room.wait_for("live")

    responses = await asyncio.gather(
        client.post(f"{room.path}/im-in"), client.post(f"{room.path}/im-in")
    )

    for response in responses:
        assert response.status_code == 200 and response.json() == {"status": "ended"}
    ended = await room.wait_for("ended")
    assert ended.joined_at is not None and ended.ended_at is not None
    assert ended.summary and ended.summary["tldr"] == "Meeting recap."
    assert room.deletes == 1
    room.check.assert_awaited_once()
    bedrock.converse_tool.assert_awaited_once()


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


async def test_overlapping_failed_start_allows_a_later_explicit_retry(
    client: httpx.AsyncClient, room: TeamsRoom, monkeypatch: pytest.MonkeyPatch
) -> None:
    room.fail_start = True
    # Both requests observe the original state before the first bot request.
    read = room.store.get_meeting
    ready = asyncio.Event()
    snapshots = 0

    async def read_together(meeting_id: str) -> Meeting | None:
        nonlocal snapshots
        meeting = await read(meeting_id)
        snapshots += 1
        if snapshots == 2:
            ready.set()
        await ready.wait()
        return meeting

    monkeypatch.setattr(room.store, "get_meeting", read_together)
    async with asyncio.timeout(3):
        starts = await asyncio.gather(*(client.post(f"{room.path}/start") for _ in range(2)))
    assert sorted(response.status_code for response in starts) == [202, 502]
    assert room.starts == 1
    room.fail_start = False
    assert (await client.post(f"{room.path}/start")).status_code == 202
    await room.wait_for("live")
    assert room.starts == 2


async def test_failure_before_admission_stays_failed(
    client: httpx.AsyncClient, room: TeamsRoom
) -> None:
    room.status = "failed"
    assert (await client.post(f"{room.path}/start")).status_code == 202
    failed = await room.wait_for("failed")
    assert failed.vexa_status == "failed" and failed.joined_at is None
    assert failed.error and failed.ended_at is not None


@pytest.mark.parametrize("speech", [False, True])
async def test_vexa_failure_after_admission_ends_meeting(
    client: httpx.AsyncClient, room: TeamsRoom, monkeypatch: pytest.MonkeyPatch, speech: bool
) -> None:
    monkeypatch.setattr("app.sources.vexa_live.STATUS_POLL_S", 0.03)
    room.segment_ready = speech
    assert (await client.post(f"{room.path}/start")).status_code == 202
    assert (await room.wait_for("live")).vexa_status == "active"
    room.status = "failed"
    ended = await room.wait_for("ended")
    assert ended.vexa_status == "failed" and ended.ended_at is not None
    assert ended.joined_at is None
    if speech:
        lines = await room.store.get_transcript(room.meeting_id)
        assert [line.text for line in lines] == [FINAL["text"]]
        room.check.assert_awaited_once()
        assert room.check.await_args.kwargs["window"] == lines


@pytest.mark.parametrize("action", ["stop", "im-in"])
@pytest.mark.parametrize(
    "delete_code, final_code",
    [(None, None), (404, 404), (503, 404), (503, 200), (200, None)],
)
async def test_local_leave_preserves_unchecked_speech_when_vexa_fails(
    client: httpx.AsyncClient,
    room: TeamsRoom,
    action: str,
    delete_code: int | None,
    final_code: int | None,
) -> None:
    room.segment_ready = True
    room.delete_code, room.final_code = delete_code, final_code
    assert (await client.post(f"{room.path}/start")).status_code == 202
    live = await room.wait_for("live")
    assert live.vexa_status == "active" and live.t0 == FINAL["start"]
    room.check.assert_not_awaited()

    await assert_leave_once(client, room, action)
    assert room.final_polls > 0


@pytest.mark.parametrize("ending", ["completed", "shutdown", "disconnect"])
async def test_final_check_before_summary_when_live_capture_ends(
    client: httpx.AsyncClient,
    room: TeamsRoom,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    ending: str,
) -> None:
    async def summary(meeting: Meeting, store: Store) -> dict[str, str]:
        saved = await store.get_transcript(meeting.meeting_id)
        room.check.assert_awaited_once()
        assert room.check.await_args.kwargs["window"] == saved
        return {"tldr": saved[-1].text}

    monkeypatch.setattr(main, "MeetingRunner", partial(main.MeetingRunner, summary_hook=summary))
    monkeypatch.setattr("app.sources.vexa_live.STATUS_POLL_S", 0.03)
    room.segment_ready = ending != "completed"
    if ending != "completed":
        room.delete_code = room.final_code = None
    if ending == "disconnect":
        monkeypatch.setattr("app.sources.vexa_live.RETRY_WINDOW_S", 0.05)
        # The first transcript confirms admission. Even the first status poll can fail.
        monkeypatch.setattr(
            VexaClient, "get_meeting_status", AsyncMock(side_effect=VexaError("Disconnected"))
        )

    assert (await client.post(f"{room.path}/start")).status_code == 202
    if ending != "disconnect":
        await room.wait_for("live")
        if ending == "shutdown":
            await main.stop_all_runners()
        else:
            room.status = "completed"
    ended = await room.wait_for("ended")
    assert ended.error is None and ended.ended_at is not None
    assert ended.summary == {"tldr": FINAL["text"]}
    room.check.assert_awaited_once()
    if ending == "completed":
        assert room.deletes == 0 and ended.vexa_status == "completed"
    else:
        assert room.deletes == 1 and room.final_polls > 0
        assert "Vexa stop failed" in caplog.text and "final Vexa fetch failed" in caplog.text
        assert FINAL["text"] not in caplog.text


@pytest.mark.parametrize("offline", [True, False])
async def test_stop_after_api_restart(
    client: httpx.AsyncClient, room: TeamsRoom, offline: bool
) -> None:
    await room.store.update_meeting(
        room.meeting_id,
        status="live",
        vexa_status="active",
        platform="teams",
        native_meeting_id=NATIVE_ID,
    )
    if offline:
        room.delete_code = room.final_code = None
        response = await client.post(f"{room.path}/stop")
        assert response.json() == {"status": "ended"}
        room.check.assert_not_awaited()
    else:
        await assert_leave_once(client, room, "im-in")
    assert room.deletes == 1 and room.final_polls > 0 and room.starts == 0


async def test_resume_existing_bot_uses_saved_clock_and_sequence(
    client: httpx.AsyncClient, room: TeamsRoom
) -> None:
    # Explicitly retry a failed join for which Vexa still has a bot.
    room.existing_bot = True
    await room.store.update_meeting(
        room.meeting_id,
        status="failed",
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


async def test_startup_only_fails_stale_interrupted_meetings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)
    old = now - timedelta(hours=1)
    recent = now - timedelta(minutes=2)
    monkeypatch.setattr(main, "utc_now", lambda: now)
    monkeypatch.setattr(main, "get_settings", lambda: Settings(_env_file=None, API_KEY="test"))
    store = MemoryStore()
    for mid, status, since in [
        ("lobby", "joining", old),
        ("legacy", "live", None),
        ("fresh", "joining", recent),
        ("admitted", "live", recent),
        ("finished", "ended", old),
        ("planned", "scheduled", old),
        ("ignored", "cancelled", old),
        ("failed", "failed", old),
    ]:
        await store.create_meeting(
            Meeting(
                meeting_id=mid,
                display_name="Sam",
                created_at=old,
                status=status,
                status_since=since,
            )
        )
    before = await store.list_meetings("demo")
    app = main.create_app()
    app.dependency_overrides[main.get_store] = lambda: store
    async with app.router.lifespan_context(app):
        for original in before:
            after = await store.get_meeting(original.meeting_id)
            assert main.get_runner(original.meeting_id) is None
            if original.meeting_id in {"lobby", "legacy"}:
                assert after.status == "failed" and after.error == "The server restarted."
                assert after.ended_at == now
            else:
                assert after == original


async def test_double_start_after_active_or_ended_does_not_request_bot(
    client: httpx.AsyncClient, room: TeamsRoom, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    assert (await client.post(f"{room.path}/start")).status_code == 202
    live = await room.wait_for("live")
    assert live.status_since and live.status_since >= live.created_at
    assert (await client.post(f"{room.path}/start")).json() == {"status": "live"}
    await assert_leave_once(client, room, "stop")
    assert (await client.post(f"{room.path}/start")).json() == {"status": "ended"}
    assert room.starts == 1
    messages = [record.message for record in caplog.records if room.meeting_id in record.message]
    assert sum("bot requested" in line for line in messages) == 1
    assert all("link-code" not in line and FINAL["text"] not in line for line in messages)
