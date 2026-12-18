import asyncio
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.sources import transcript_file
from app.sources.transcript_file import TranscriptFileSource


@pytest.fixture
def transcript(tmp_path: Path) -> Path:
    path = tmp_path / "sample.transcript.json"
    lines = [
        {"speaker": "Speaker 2", "text": "Ready?", "start_s": 1, "end_s": 4},
        {"speaker": "Speaker 1", "text": "Ready.", "start_s": 6, "end_s": 10},
    ]
    path.write_text(json.dumps({"lines": lines}), encoding="utf-8")
    return path


async def test_speed_zero_emits_immediately_in_file_order(transcript: Path) -> None:
    source = TranscriptFileSource("demo", transcript, speed=0)
    async with asyncio.timeout(2):
        lines = [line async for line in source.lines()]
    assert [(line.meeting_id, line.seq, line.speaker, line.text) for line in lines] == [
        ("demo", 0, "Speaker 2", "Ready?"),
        ("demo", 1, "Speaker 1", "Ready."),
    ]
    assert [(line.start_s, line.end_s) for line in lines] == [(1, 4), (6, 10)]


async def test_absolute_pacing_continues_while_consumer_busy(
    transcript: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Mock(wraps=asyncio)
    clock.get_running_loop.return_value = Mock(time=Mock(side_effect=[100, 100, 102.25]))
    second_wait = asyncio.Event()
    delays = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 2:
            second_wait.set()
        await asyncio.sleep(0)

    clock.sleep = sleep
    monkeypatch.setattr(transcript_file, "asyncio", clock)
    source = TranscriptFileSource("demo", transcript, speed=2)
    iterator = source.lines()
    async with asyncio.timeout(2):
        assert (await anext(iterator)).seq == 0
        await second_wait.wait()
        assert delays == [2, 2.75]
        assert [line.seq async for line in iterator] == [1]


async def test_stop_unblocks_waiting_consumer(
    transcript: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleeping = asyncio.Event()

    async def sleep(_delay: float) -> None:
        sleeping.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(transcript_file, "asyncio", Mock(wraps=asyncio, sleep=sleep))
    source = TranscriptFileSource("demo", transcript)
    pending = asyncio.create_task(anext(source.lines()))
    async with asyncio.timeout(2):
        await sleeping.wait()
        await source.stop()
        await source.stop()
        with pytest.raises(StopAsyncIteration):
            await pending


async def test_capture_error_reaches_consumer(tmp_path: Path) -> None:
    source = TranscriptFileSource("demo", tmp_path / "missing.json", speed=0)
    with pytest.raises(FileNotFoundError):
        await anext(source.lines())
