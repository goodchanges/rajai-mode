import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import timedelta
from unittest.mock import AsyncMock, call

import httpx
import pytest

from app.config import Settings
from app.engine.runner import MeetingRunner
from app.models import Meeting, TranscriptLine
from app.sources import vexa_live
from app.sources.vexa_live import VexaLiveSource
from app.store.memory import MemoryStore
from app.vexa_client import VexaClient, VexaError

EPOCH = 1797660869.124


def segment(start: float, text: str, **fields: object) -> dict[str, object]:
    return {
        "start": EPOCH + start,
        "end": EPOCH + start + 0.75,
        "completed": True,
        "text": text,
        **fields,
    }


@pytest.fixture
def meeting() -> Meeting:
    return Meeting(
        meeting_id="m",
        display_name="Ayush",
        platform="teams",
        native_meeting_id="12345",
        status="joining",
    )


@pytest.fixture
async def snapshots() -> AsyncIterator[tuple[VexaClient, list[dict[str, object]]]]:
    pending: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/transcripts/teams/12345"
        return httpx.Response(200, json=pending.pop(0))

    settings = Settings(_env_file=None, VEXA_API_URL="http://vexa.test", VEXA_API_KEY="test")
    async with aclosing(VexaClient(settings, transport=httpx.MockTransport(respond))) as client:
        yield client, pending


async def test_rewritten_drafts_order_dedup_and_terminal_fetch(
    meeting: Meeting,
    snapshots: tuple[VexaClient, list[dict[str, object]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vexa_live, "STATUS_POLL_S", 0)
    admitted = meeting.created_at + timedelta(minutes=5)
    clock = iter([admitted])
    monkeypatch.setattr(vexa_live, "utc_now", lambda: next(clock))
    client, pending = snapshots
    store = MemoryStore()
    await store.create_meeting(meeting)

    draft = segment(-4, "Provisional", segment_id="a", completed=False)
    first = segment(0, "Are yous?", segment_id="a", speaker="AYUSH VERMA")
    second = segment(2, "More.", speaker="")
    third = segment(3, "More.")
    final = segment(5, "The 38th.", segment_id="b")
    pending.extend(
        [
            {"segments": [draft]},
            {"status": "awaiting_admission"},
            {"segments": [third, first, second, second, dict(final, completed=False)]},
            {"status": "active"},
            {"segments": [dict(first, text="Duplicate ID"), second, third]},
            {"status": "completed"},
            {"segments": [first, second, third, final, dict(final, segment_id="c")]},
        ]
    )
    source = VexaLiveSource(meeting, client, poll_s=0, store=store)
    async with asyncio.timeout(2):
        lines = [line async for line in source.lines()]
    assert not pending
    assert [line.seq for line in lines] == list(range(5))
    assert [line.text for line in lines] == [
        "Are yous?",
        "More.",
        "More.",
        "The 38th.",
        "The 38th.",
    ]
    assert [line.start_s for line in lines] == [0, 2, 3, 5, 5]
    assert [line.end_s for line in lines] == [0.75, 2.75, 3.75, 5.75, 5.75]
    assert [line.speaker for line in lines[:3]] == ["AYUSH VERMA", "Speaker 1", "Speaker 1"]
    saved = await store.get_meeting("m")
    assert saved and saved.vexa_status == "completed" and saved.t0 == EPOCH
    assert meeting.t0 == EPOCH and meeting.vexa_status == "completed"
    assert saved.status_since == meeting.status_since == admitted


async def test_stop_drains_buffer_and_wakes_long_poll(
    meeting: Meeting, snapshots: tuple[VexaClient, list[dict[str, object]]]
) -> None:
    client, pending = snapshots
    first = segment(0, "One", segment_id="a")
    pending.extend(
        [
            {"segments": [first, segment(1, "Two")]},
            {"status": "active"},
            {"segments": [first, segment(2, "Last")]},
        ]
    )
    source = VexaLiveSource(meeting, client, poll_s=60)
    async with asyncio.timeout(2):
        lines = source.lines()
        assert (await anext(lines)).text == "One"
        await source.stop()
        await source.stop()
        assert [line.text async for line in lines] == ["Two", "Last"]
    assert not pending


async def test_restart_resumes_clock_and_sequence_across_store_pages(
    meeting: Meeting, snapshots: tuple[VexaClient, list[dict[str, object]]]
) -> None:
    client, pending = snapshots
    store = MemoryStore()
    meeting.t0 = EPOCH
    await store.create_meeting(meeting)
    await store.append_transcript_lines(
        [
            TranscriptLine(
                meeting_id="m",
                seq=i,
                text=f"Line {i}",
                start_s=i,
                end_s=i + 0.75,
                segment_id=str(i) if i < 500 else None,
            )
            for i in range(501)
        ]
    )
    restored = await store.get_meeting("m")
    assert restored is not None
    snapshot = {
        "segments": [
            segment(499, "Updated text", segment_id="499"),
            segment(500, "Line 500"),
            segment(502, "Next", segment_id="new"),
        ]
    }
    pending.extend([snapshot, {"status": "failed"}, snapshot])
    source = VexaLiveSource(restored, client, store=store)
    async with asyncio.timeout(2):
        lines = [line async for line in source.lines()]
    assert [(line.seq, line.text, line.start_s) for line in lines] == [(501, "Next", 502)]
    assert restored.t0 == EPOCH and restored.vexa_status == "failed"
    assert not pending


async def test_malformed_segment_does_not_expose_speech_in_error(
    meeting: Meeting, snapshots: tuple[VexaClient, list[dict[str, object]]]
) -> None:
    client, pending = snapshots
    pending.append({"segments": [{"completed": True, "text": "private speech"}]})
    source = VexaLiveSource(meeting, client)
    with pytest.raises(VexaError, match="completed segment") as error:
        await anext(source.lines())
    assert "private speech" not in str(error.value)


@pytest.mark.parametrize("stop_fails", [False, True])
async def test_host_never_admits_bot(
    meeting: Meeting, monkeypatch: pytest.MonkeyPatch, stop_fails: bool
) -> None:
    assert vexa_live.ADMISSION_TIMEOUT_S == 600
    monkeypatch.setattr(vexa_live, "ADMISSION_TIMEOUT_S", 0.01)
    client = AsyncMock(spec=VexaClient)
    client.get_transcript_snapshot.return_value = ([], "awaiting_admission")
    client.get_meeting_status.return_value = "awaiting_admission"
    if stop_fails:
        client.stop_bot.side_effect = VexaError("Vexa unavailable")
    store = MemoryStore()
    await store.create_meeting(meeting)
    runner = MeetingRunner(
        meeting,
        VexaLiveSource(meeting, client, store=store, leave_on_stop=True),
        store,
        AsyncMock(),
        AsyncMock(),
        Settings(_env_file=None, STORE="memory"),
        summary_hook=None,
    )
    # The lobby deadline wakes capture even between ordinary two-second polls.
    async with asyncio.timeout(1):
        await runner.run()
    client.stop_bot.assert_awaited_once_with("teams", "12345")
    failed = await store.get_meeting(meeting.meeting_id)
    assert failed and failed.status == "failed" and failed.ended_at
    assert failed.error == "The host didn't let the notetaker in."


async def test_vexa_retries_back_off_and_keep_confirmed_speech(
    meeting: Meeting, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=vexa_live.logger.name)
    first = segment(0, "Private speech")
    last = segment(3, "Also private")
    client = AsyncMock(spec=VexaClient)
    client.get_transcript_snapshot.side_effect = [
        ([first], "active"),
        VexaError("HTTP 503"),
        VexaError("Vexa timed out"),
        ([first, last], "completed"),
        ([first, last], "completed"),
    ]
    client.get_meeting_status.side_effect = [VexaError("HTTP 500"), "active"]
    source = VexaLiveSource(meeting, client, poll_s=0)
    wait = AsyncMock()
    monkeypatch.setattr(source, "_wait", wait)
    assert [line.text async for line in source.lines()] == ["Private speech", "Also private"]
    # A successful status read resets the delay before the next outage.
    assert [c for c in wait.await_args_list if c.args[0] > 0] == [call(1), call(1), call(2)]
    assert caplog.text.count("Meeting m status=live") == 1
    assert "Meeting m Vexa status=active" in caplog.text
    assert "Meeting m Vexa status=completed" in caplog.text
    assert "HTTP 503" in caplog.text and "Vexa polling recovered" in caplog.text
    assert "private" not in caplog.text.lower()


async def test_retry_budget_bounds_in_flight_call_and_final_fetch_still_runs(
    meeting: Meeting, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert vexa_live.RETRY_WINDOW_S == 60
    monkeypatch.setattr(vexa_live, "RETRY_WINDOW_S", 0.01)
    client = AsyncMock(spec=VexaClient)
    client.get_transcript_snapshot.side_effect = [
        ([], "active"),
        ([segment(0, "Last words")], "completed"),
    ]

    async def status(platform: str, native_id: str) -> str:
        if client.get_meeting_status.await_count == 1:
            raise VexaError("Disconnected")
        if client.get_meeting_status.await_count == 2:
            await asyncio.Event().wait()
        return "completed"

    client.get_meeting_status.side_effect = status
    source = VexaLiveSource(meeting, client, leave_on_stop=True)
    monkeypatch.setattr(source, "_wait", AsyncMock())
    async with asyncio.timeout(1):
        assert [line.text async for line in source.lines()] == ["Last words"]
    client.stop_bot.assert_awaited_once_with("teams", "12345")
    assert "Vexa retries exhausted" in caplog.text


async def test_user_stop_interrupts_backoff(meeting: Meeting) -> None:
    client = AsyncMock(spec=VexaClient)
    client.get_transcript_snapshot.side_effect = [
        ([segment(0, "First")], "active"),
        ([segment(1, "Last")], "completed"),
    ]
    client.get_meeting_status.side_effect = [VexaError("HTTP 503"), "completed"]
    source = VexaLiveSource(meeting, client, leave_on_stop=True)
    async with asyncio.timeout(0.5):
        lines = source.lines()
        assert (await anext(lines)).text == "First"
        await source.stop()
        assert [line.text async for line in lines] == ["Last"]
    client.stop_bot.assert_awaited_once()


async def test_admission_cancels_lobby_deadline_before_slow_status_poll(
    meeting: Meeting, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vexa_live, "ADMISSION_TIMEOUT_S", 0.01)
    client = AsyncMock(spec=VexaClient)
    meeting.vexa_status = "awaiting_admission"
    client.get_transcript_snapshot.side_effect = [
        ([], "active"),
        ([segment(0, "Welcome")], "completed"),
    ]

    async def status(platform: str, native_id: str) -> str:
        await asyncio.sleep(0.03)
        return "completed"

    client.get_meeting_status.side_effect = status
    source = VexaLiveSource(meeting, client, leave_on_stop=True)
    assert [line.text async for line in source.lines()] == ["Welcome"]
    client.stop_bot.assert_not_awaited()
