import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError
from pydantic import JsonValue

from app import bedrock
from app.config import Settings
from app.engine.ai_check import AiChecker, CheckTrace
from app.engine.runner import Dispatcher, MeetingRunner, SummaryHook, get_runner
from app.models import Alert, Level, Meeting, TranscriptLine, User, WakeDecision
from app.sources.base import TranscriptSource
from app.sources.transcript_file import TranscriptFileSource
from app.store.base import Store
from app.store.memory import MemoryStore

NOW = datetime(2026, 12, 18, tzinfo=UTC)


class FakeAiChecker:
    def __init__(self, *decisions: list[WakeDecision] | Exception) -> None:
        self.decisions = iter(decisions)
        self.checks: list[tuple[float, list[float]]] = []
        self.history: list[list[str]] = []

    async def check(
        self,
        *,
        window: list[TranscriptLine],
        last_check_s: float,
        alerts_sent: list[Alert],
        **context: object,
    ) -> list[WakeDecision]:
        await asyncio.sleep(0)  # Give a buffered source time to produce later lines.
        self.checks.append((last_check_s, [line.end_s for line in window]))
        self.history.append([alert.rule for alert in alerts_sent])
        result = next(self.decisions, [])
        if isinstance(result, Exception):
            raise result
        return result


def replay(tmp_path: Path, *entries: tuple[float, str]) -> TranscriptFileSource:
    lines = [
        {"speaker": "Sam", "text": text, "start_s": end - 0.5, "end_s": end}
        for end, text in entries
    ]
    path = tmp_path / "test.transcript.json"
    path.write_text(json.dumps({"lines": lines}), encoding="utf-8")
    return TranscriptFileSource("m", path, speed=0)


async def make_runner(
    store: MemoryStore,
    source: TranscriptSource,
    checker: FakeAiChecker | AiChecker,
    dispatcher: Dispatcher | None = None,
    *,
    on_gate: Callable[[WakeDecision, Alert | None], None] | None = None,
    summary_hook: SummaryHook | None = None,
    live: bool = False,
) -> MeetingRunner:
    meeting = Meeting(
        meeting_id="m",
        display_name="Ayush",
        nicknames=["Ayu"],
        source_kind="live" if live else "replay_transcript",
        status="live" if live else "scheduled",
        vexa_status="active" if live else None,
    )
    await store.create_meeting(meeting)
    settings = Settings(_env_file=None, STORE="memory", AI_CHECK_INTERVAL_S=15, CALL_COOLDOWN_S=300)
    return MeetingRunner(
        meeting,
        source,
        store,
        checker,
        dispatcher or AsyncMock(),
        settings,
        lambda: NOW,
        on_gate=on_gate,
        summary_hook=summary_hook,
    )


async def test_instant_replay_checks_only_through_trigger_and_finishes_tail(tmp_path: Path) -> None:
    store, checker = MemoryStore(), FakeAiChecker()
    ends = [14, 15, 29, 30, 137, 139]
    source = replay(tmp_path, *((end, "General discussion.") for end in ends))
    runner = await make_runner(store, source, checker)
    await runner.run()
    assert checker.checks == [
        (0, [14, 15]),
        (15, [14, 15, 29, 30]),
        (30, [29, 30, 137]),
        (137, [29, 30, 137, 139]),
    ]
    assert [line.end_s for line in await store.get_transcript("m")] == ends
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.ended_at == NOW


async def test_startup_thumbs_down_reach_every_ai_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MemoryStore()
    feedback = [
        {"rule": "Updates", "quote": f"Example {i}", "reason": "Routine"} for i in range(12)
    ]
    await store.put_user(User(recent_thumbs_down=feedback))
    get_user = AsyncMock(wraps=store.get_user)
    monkeypatch.setattr(store, "get_user", get_user)
    source = replay(tmp_path, (15, "First point."), (20, "Ayu, can you help?"), (21, "Last."))
    original_lines = source.lines

    async def lines() -> AsyncIterator[TranscriptLine]:
        # A change before the first line must not replace the meeting's startup snapshot.
        await store.put_user(User())
        async for line in original_lines():
            yield line

    monkeypatch.setattr(source, "lines", lines)
    converse = AsyncMock(return_value={"decisions": []})
    checker = AiChecker(settings=Settings(_env_file=None, STORE="memory"), converse=converse)
    check = AsyncMock(wraps=checker.check)
    monkeypatch.setattr(checker, "check", check)
    runner = await make_runner(store, source, checker)
    await runner.run()

    get_user.assert_awaited_once_with("demo")
    assert check.await_count == converse.await_count == 3  # Periodic, addressed, final.
    for request, call in zip(check.await_args_list, converse.await_args_list, strict=True):
        assert request.kwargs["recent_thumbs_down"] == feedback[-10:]
        prompt = call.args[2][0]["content"][0]["text"]
        assert json.loads(prompt.splitlines()[0])["recent_thumbs_down"] == feedback[-10:]


async def test_addressed_name_can_trigger_after_five_seconds(tmp_path: Path) -> None:
    store, checker = MemoryStore(), FakeAiChecker()
    source = replay(
        tmp_path,
        (15, "We have a few questions."),
        (19, "Ayush, can you help?"),
        (20, "Ayu, please send it."),
        (25, "Ayush sent the file."),
        (35, "Moving on."),
    )
    runner = await make_runner(store, source, checker)
    await runner.run()
    assert [ends[-1] for _, ends in checker.checks] == [15, 20, 35]


def wake(level: Level, rule: str, quote: str) -> WakeDecision:
    return WakeDecision(wake=True, level=level, rule=rule, quote=quote, reason="Your work changed.")


class PausedSource:
    """Wait for the runner to request another line before simulating silence."""

    def __init__(self) -> None:
        self.pending: asyncio.Queue[TranscriptLine | None] = asyncio.Queue()
        self.seq = 0

    async def say(self, start: float, end: float, text: str) -> None:
        self.pending.put_nowait(
            TranscriptLine(meeting_id="m", seq=self.seq, start_s=start, end_s=end, text=text)
        )
        self.seq += 1
        await self.pending.join()

    async def lines(self) -> AsyncIterator[TranscriptLine]:
        while (line := await self.pending.get()) is not None:
            yield line
            self.pending.task_done()

    async def stop(self) -> None:
        self.pending.put_nowait(None)


@pytest.mark.parametrize("live", [True, False])
async def test_only_live_checks_idle_speech_and_keeps_reading(
    monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    monkeypatch.setattr("app.engine.runner.LIVE_IDLE_S", 0.03)
    source, checker = PausedSource(), FakeAiChecker()
    runner = await make_runner(MemoryStore(), source, checker, live=live)
    async with asyncio.timeout(2):
        assert runner.start()
        try:
            await source.say(1, 2, "General discussion.")
            assert not checker.checks
            await asyncio.sleep(0.12)  # Several idle intervals, still no EOF.
            assert checker.checks == ([(0, [2])] if live else [])
            await source.say(16, 17, "Moving on.")
        finally:
            await runner.stop()
    assert checker.checks == ([(0, [2]), (2, [2, 17])] if live else [(0, [2, 17])])


@pytest.mark.parametrize("end_s", [39.168, 35.84])
async def test_live_final_address_is_deferred_and_overlap_is_new(
    monkeypatch: pytest.MonkeyPatch, end_s: float
) -> None:
    if end_s == 35.84:
        monkeypatch.setattr("app.engine.runner.NAME_GAP_S", 0.1)
    request = "I use, please check the payment bug."
    decision = wake("notify", "Payment bug", request)
    converse = AsyncMock(side_effect=[{"decisions": []}, {"decisions": [decision.model_dump()]}])
    checks: asyncio.Queue[CheckTrace] = asyncio.Queue()
    checker = AiChecker(
        settings=Settings(_env_file=None, STORE="memory"),
        converse=converse,
        on_check=checks.put_nowait,
    )
    store, source = MemoryStore(), PausedSource()
    runner = await make_runner(store, source, checker, live=True)
    async with asyncio.timeout(4):
        assert runner.start()
        try:
            await source.say(33, 35.84, "First point.")
            assert (await checks.get()).new_seqs == {0}
            await source.say(34.724, end_s, request)
            assert checks.empty()
            # The ordinary six-second idle check and EOF are both too late.
            assert (await checks.get()).new_seqs == {1}
        finally:
            await runner.stop()
    assert converse.await_count == 2
    (alert,) = await store.list_alerts("m")
    assert (alert.quote, alert.at_s) == (request, end_s)


async def test_live_intervening_speech_cannot_postpone_addressed_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.engine.runner.NAME_GAP_S", 0.15)
    source, checker = PausedSource(), FakeAiChecker()
    runner = await make_runner(MemoryStore(), source, checker, live=True)
    async with asyncio.timeout(2):
        assert runner.start()
        try:
            await source.say(14, 15, "First point.")
            await source.say(15, 15.01, "Ayush, can you help?")
            assert len(checker.checks) == 1
            # Keep receiving overlapping speech without advancing the meeting clock.
            while len(checker.checks) == 1:
                await source.say(15.01, 15.02, "More discussion.")
                await asyncio.sleep(0.02)
            assert checker.checks[1][1][:3] == [15, 15.01, 15.02]
        finally:
            await runner.stop()


async def test_noise_and_highlights_with_background_delivery(tmp_path: Path) -> None:
    store = MemoryStore()
    source = replay(
        tmp_path,
        (15, "Cut spending."),
        (30, "No new tools."),
        (45, "QA starts Monday."),
        (60.25, "We launch early."),
    )
    checker = FakeAiChecker(
        [wake("call", "Budget", "Cut spending.")],
        [wake("call", "Budget", "No new tools.")],
        [wake("summary", "Testing", "QA starts Monday.")],
        [wake("call", "Launch", "We launch early.")],
    )
    both_started, release = asyncio.Event(), asyncio.Event()
    started: list[Alert] = []
    delivered: list[Alert] = []

    async def dispatch(meeting: Meeting, alert: Alert) -> None:
        assert alert in await store.list_alerts(meeting.meeting_id)
        started.append(alert)
        if len(started) == 2:
            both_started.set()
        await release.wait()
        delivered.append(alert)

    dispatcher = AsyncMock()
    dispatcher.dispatch.side_effect = dispatch
    runner = await make_runner(store, source, checker, dispatcher)
    async with asyncio.timeout(3), asyncio.TaskGroup() as group:
        task = group.create_task(runner.run())
        try:
            await both_started.wait()
            assert not task.done()
        finally:
            release.set()

    alerts = sorted(await store.list_alerts("m"), key=lambda alert: alert.at_s)
    assert [(alert.at_s, alert.level) for alert in alerts] == [
        (15, "call"),
        (45, "summary"),
        (60.25, "notify"),
    ]
    assert sorted(delivered, key=lambda alert: alert.at_s) == [alerts[0], alerts[2]]
    assert checker.history[1] == ["Budget"]


async def test_same_check_decisions_are_gated_in_order_and_traced(tmp_path: Path) -> None:
    store = MemoryStore()
    source = replay(
        tmp_path,
        (8, "Cut spending."),
        (11, "No new tools."),
        (15, "We launch early."),
        (16, "QA starts Monday."),
        (18, "Fix the login bug."),
    )
    first = [
        wake("call", "Budget", "Cut spending."),
        wake("call", "Budget", "No new tools."),
        wake("call", "Launch", "We launch early."),
    ]
    final = [
        wake("summary", "Testing", "QA starts Monday."),
        WakeDecision(wake=False),
        wake("notify", "Task", "Fix the login bug."),
    ]
    checker = FakeAiChecker(first, final)
    dispatcher = AsyncMock()
    events: list[tuple[WakeDecision, Alert | None]] = []
    runner = await make_runner(
        store, source, checker, dispatcher, on_gate=lambda d, a: events.append((d, a))
    )
    await runner.run()

    assert checker.history == [[], ["Budget", "Launch"]]
    assert [decision for decision, _ in events] == first + final
    assert [(d.level, a.level if a else None) for d, a in events] == [
        ("call", "call"),
        ("call", None),
        ("call", "notify"),
        ("summary", "summary"),
        (None, None),
        ("notify", "notify"),
    ]
    admitted = [alert for _, alert in events if alert is not None]
    assert [alert.at_s for alert in admitted] == [15, 15, 18, 18]
    assert {a.alert_id: a for a in await store.list_alerts("m")} == {
        a.alert_id: a for a in admitted
    }
    assert [call.args[1] for call in dispatcher.dispatch.await_args_list] == [
        admitted[0],
        admitted[1],
        admitted[3],
    ]


async def test_failed_check_skips_window_and_later_alert_still_fires(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = MemoryStore()
    checker = FakeAiChecker(
        RuntimeError("private transcript"),
        [wake("summary", "Launch", "We launch early.")],
    )
    source = replay(
        tmp_path, (4, "First."), (15, "Second."), (18, "Third."), (30, "We launch early.")
    )
    runner = await make_runner(store, source, checker)
    await runner.run()

    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.error is None
    assert [line.seq for line in await store.get_transcript("m")] == [0, 1, 2, 3]
    assert checker.checks == [(0, [4, 15]), (15, [4, 15, 18, 30])]
    (alert,) = await store.list_alerts("m")
    assert alert.rule == "Launch" and alert.at_s == 30
    assert "AI check" in caplog.text and "15.00" in caplog.text
    assert "private transcript" not in caplog.text


@pytest.mark.parametrize(
    "failure",
    [
        ClientError({"Error": {"Code": "ThrottlingException", "Message": "Private"}}, "Converse"),
        ClientError({"Error": {"Code": "ModelTimeoutException", "Message": "Private"}}, "Converse"),
        ReadTimeoutError(endpoint_url="Private"),
        TimeoutError("Private"),
    ],
)
async def test_transient_bedrock_error_rechecks_speech_at_next_tick(
    failure: Exception,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    quote = "Private budget cut."
    decision = wake("summary", "Private rule", quote)
    tool = {"name": "report_decisions", "input": {"decisions": [decision.model_dump()]}}
    client = Mock()
    client.converse.side_effect = [
        failure,
        {"output": {"message": {"content": [{"toolUse": tool}]}}},
    ]
    monkeypatch.setattr(bedrock, "_client", lambda: client)
    monkeypatch.setattr(bedrock, "_model_modes", {})
    traces: list[CheckTrace] = []
    checker = AiChecker(settings=Settings(_env_file=None, STORE="memory"), on_check=traces.append)
    store = MemoryStore()
    source = replay(tmp_path, (15, quote), (16, "More discussion."), (30, "Next topic."))
    runner = await make_runner(store, source, checker)

    await runner.run()

    assert runner.skipped_checks == 1 and client.converse.call_count == 2
    (retry,) = traces
    assert retry.at_s == 30 and retry.new_seqs == {0, 1, 2}
    (alert,) = await store.list_alerts("m")
    assert alert.quote == quote and alert.at_s == 30
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.error is None
    code = (
        failure.response["Error"]["Code"]
        if isinstance(failure, ClientError)
        else type(failure).__name__
    )
    assert "Meeting m AI check at 15.00s decision=skipped latency_ms=" in caplog.text
    assert f"error={code}" in caplog.text
    assert "Meeting m AI check at 30.00s decision=summary latency_ms=" in caplog.text
    assert (
        f"Meeting m alert={alert.alert_id} level=summary at_s=30.00 delivery=summary_only"
        in caplog.text
    )
    assert "Meeting m status=live" in caplog.text and "Meeting m status=ended" in caplog.text
    assert "Private" not in caplog.text and decision.reason not in caplog.text


async def test_idle_live_timeout_retries_once_after_delay_without_new_speech(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr("app.engine.runner.LIVE_IDLE_S", 0.04)
    source, checker = PausedSource(), FakeAiChecker(TimeoutError())
    runner = await make_runner(MemoryStore(), source, checker, live=True)
    async with asyncio.timeout(3):
        assert runner.start()
        try:
            await source.say(1, 2, "Private speech.")
            await asyncio.sleep(0.2)
            assert checker.checks == [(0, [2]), (0, [2])]
        finally:
            await runner.stop()
    assert runner.skipped_checks == 1
    assert caplog.text.count("Meeting m AI check") == 2
    assert "decision=none latency_ms=" in caplog.text and "Private" not in caplog.text


async def test_repeated_timeout_at_eof_still_ends_meeting(tmp_path: Path) -> None:
    store, checker = MemoryStore(), FakeAiChecker(TimeoutError(), TimeoutError())
    runner = await make_runner(store, replay(tmp_path, (15, "Final request.")), checker)
    await runner.run()
    assert checker.checks == [(0, [15]), (0, [15])]
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.error is None


async def test_persistent_nova_failure_skips_periodic_and_final_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    failure = ClientError(
        {
            "Error": {
                "Code": "ModelErrorException",
                "Message": "Model produced invalid sequence as part of ToolUse. "
                "Please refer to the model tool use troubleshooting guide.",
            }
        },
        "Converse",
    )
    client = Mock()
    client.converse.side_effect = failure
    monkeypatch.setattr(bedrock, "_client", lambda: client)
    monkeypatch.setattr(bedrock, "_model_modes", {})
    store = MemoryStore()
    source = replay(tmp_path, (15, "Private speech."), (18, "Final words."))
    checker = AiChecker(settings=Settings(_env_file=None, STORE="memory"))
    runner = await make_runner(store, source, checker)
    await runner.run()

    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.ended_at == NOW
    assert meeting.error is None and get_runner("m") is None
    assert [line.seq for line in await store.get_transcript("m")] == [0, 1]
    assert await store.list_alerts("m") == []
    # Two windows each exhaust named tool, any tool and one text-only request.
    assert client.converse.call_count == 10
    assert runner.skipped_checks == 2
    assert caplog.text.count("AI check") == 2
    assert "Private speech" not in caplog.text and "Final words" not in caplog.text


@pytest.mark.parametrize("fail_summary", [True, False])
async def test_summary_hook_after_failed_final_check(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, fail_summary: bool
) -> None:
    store = MemoryStore()
    checker = FakeAiChecker(TimeoutError("private check"))
    source = replay(tmp_path, (2, "Short meeting."))

    async def summary(meeting: Meeting, saved: Store) -> dict[str, JsonValue]:
        assert checker.checks == [(0, [2])]
        assert [line.seq for line in await saved.get_transcript(meeting.meeting_id)] == [0]
        if fail_summary:
            raise RuntimeError("private summary")
        return {"tldr": "Short meeting."}

    runner = await make_runner(store, source, checker, summary_hook=summary)
    await runner.run()
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.error is None
    assert await store.list_alerts("m") == []
    assert "AI check" in caplog.text
    if fail_summary:
        assert meeting.summary is None
        assert meeting.summary_error and "RuntimeError" in meeting.summary_error
        assert "summary" in caplog.text.lower()
    else:
        assert meeting.summary == {"tldr": "Short meeting."} and meeting.summary_error is None
    assert "private" not in caplog.text + (meeting.summary_error or "")


async def test_malformed_summary_cannot_break_final_write(tmp_path: Path) -> None:
    store = MemoryStore()
    runner = await make_runner(
        store,
        replay(tmp_path, (2, "Hi.")),
        FakeAiChecker(),
        summary_hook=AsyncMock(return_value={"tldr": object()}),
    )
    await runner.run()
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended" and meeting.summary is None
    assert meeting.summary_error and "ValidationError" in meeting.summary_error


class IdleSource:
    def __init__(self) -> None:
        self.idle = asyncio.Event()
        self.stopped = asyncio.Event()

    async def lines(self) -> AsyncIterator[TranscriptLine]:
        for i in range(26):
            yield TranscriptLine(
                meeting_id="m", seq=i, text="Hi", start_s=i / 10, end_s=(i + 1) / 10
            )
        self.idle.set()
        await self.stopped.wait()

    async def stop(self) -> None:
        self.stopped.set()


async def test_flush_by_count_then_by_time_while_idle_and_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.engine.runner.FLUSH_INTERVAL_S", 0.1)
    batches: list[int] = []
    flushed = asyncio.Event()

    class RecordingStore(MemoryStore):
        async def append_transcript_lines(self, lines: list[TranscriptLine]) -> None:
            await super().append_transcript_lines(lines)
            batches.append(len(lines))
            if sum(batches) == 26:
                flushed.set()

    store, source, checker = RecordingStore(), IdleSource(), FakeAiChecker()
    runner = await make_runner(store, source, checker)
    async with asyncio.timeout(4), asyncio.TaskGroup() as group:
        group.create_task(runner.run())
        await source.idle.wait()
        meeting = await store.get_meeting("m")
        assert meeting and meeting.status == "live"
        await flushed.wait()
        assert batches == [25, 1]
        await runner.stop()
    assert source.stopped.is_set()
    assert [ends[-1] for _, ends in checker.checks] == [2.6]
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "ended"


@pytest.mark.parametrize("live", [True, False])
async def test_failed_write_stops_idle_capture_and_releases_registry(live: bool) -> None:
    class BrokenStore(MemoryStore):
        async def append_transcript_lines(self, lines: list[TranscriptLine]) -> None:
            raise RuntimeError("Write failed")

    store, source = BrokenStore(), IdleSource()
    runner = await make_runner(store, source, FakeAiChecker(), live=live)
    async with asyncio.timeout(3):
        await runner.run()
    meeting = await store.get_meeting("m")
    if live:
        assert meeting and meeting.status == "ended" and meeting.error
        assert "RuntimeError" in meeting.error
    else:
        assert meeting and meeting.status == "failed" and meeting.error == "Write failed"
    assert source.stopped.is_set()
    assert get_runner("m") is None


async def test_source_stop_failure_is_contained_and_pending_lines_are_saved() -> None:
    class BrokenStop(IdleSource):
        async def stop(self) -> None:
            raise RuntimeError("Stop failed")

    store, source = MemoryStore(), BrokenStop()
    runner = await make_runner(store, source, FakeAiChecker())
    async with asyncio.timeout(3):
        assert runner.start()
        await source.idle.wait()
        await runner.stop()
    meeting = await store.get_meeting("m")
    assert meeting and meeting.status == "failed" and meeting.error == "Stop failed"
    assert len(await store.get_transcript("m")) == 26
    assert get_runner("m") is None


@pytest.mark.parametrize("live", [True, False])
async def test_failed_delivery_waits_for_other_deliveries(
    tmp_path: Path, live: bool, caplog: pytest.LogCaptureFixture
) -> None:
    store = MemoryStore()
    source = replay(tmp_path, (15, "Early launch."), (30, "Cut spending."))
    checker = FakeAiChecker(
        [wake("notify", "Launch", "Early launch.")],
        [wake("notify", "Budget", "Cut spending.")],
    )
    delivered = asyncio.Event()

    async def dispatch(meeting: Meeting, alert: Alert) -> None:
        assert meeting.status == "live"
        if alert.rule == "Launch":
            raise RuntimeError("Delivery failed")
        await asyncio.sleep(0)
        delivered.set()

    dispatcher = AsyncMock()
    dispatcher.dispatch.side_effect = dispatch
    runner = await make_runner(store, source, checker, dispatcher, live=live)
    await runner.run()
    assert delivered.is_set()
    meeting = await store.get_meeting("m")
    if live:
        assert meeting and meeting.status == "ended" and meeting.error is None
        assert "alert delivery failed (RuntimeError)" in caplog.text
    else:
        assert meeting and meeting.status == "failed" and meeting.error == "Delivery failed"
    assert len(await store.list_alerts("m")) == 2
