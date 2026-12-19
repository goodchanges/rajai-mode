import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing

import httpx
import pytest

from app.config import Settings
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
