"""Run a single meeting on its transcript clock."""

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Protocol

from pydantic import JsonValue, TypeAdapter

from app.config import Settings
from app.engine.ai_check import WINDOW_SECONDS, AiChecker
from app.engine.name_check import NameMatcher
from app.engine.noise import NoiseGate
from app.models import Alert, Meeting, TranscriptLine, WakeDecision, utc_now
from app.sources.base import TranscriptSource
from app.store.base import Store

logger = logging.getLogger(__name__)
FLUSH_INTERVAL_S = 2.0
_running: dict[str, "MeetingRunner"] = {}


type SummaryHook = Callable[[Meeting, Store], Awaitable[dict[str, JsonValue]]]


class Dispatcher(Protocol):
    async def dispatch(self, meeting: Meeting, alert: Alert) -> None: ...


class LoggingDispatcher:
    async def dispatch(self, meeting: Meeting, alert: Alert) -> None:
        logger.info("Meeting %s: %s at %.2fs", meeting.meeting_id, alert.level, alert.at_s)


def get_runner(meeting_id: str) -> "MeetingRunner | None":
    return _running.get(meeting_id)


def live_runner_active() -> bool:
    return any(runner.meeting.source_kind == "live" for runner in _running.values())


async def stop_all_runners() -> None:
    await asyncio.gather(*(runner.stop() for runner in list(_running.values())))


async def _write_batches(store: Store, queue: asyncio.Queue[TranscriptLine | None]) -> None:
    """A slow AI check or a silent speaker must not hold up a pending write."""
    while (line := await queue.get()) is not None:
        batch = [line]
        try:
            async with asyncio.timeout(FLUSH_INTERVAL_S):
                while len(batch) < 25:
                    line = await queue.get()
                    if line is None:
                        break
                    batch.append(line)
        except TimeoutError:
            pass
        await store.append_transcript_lines(batch)
        if line is None:
            return


class MeetingRunner:
    def __init__(
        self,
        meeting: Meeting,
        source: TranscriptSource,
        store: Store,
        ai_checker: AiChecker,
        dispatcher: Dispatcher,
        settings: Settings,
        clock_fn: Callable[[], datetime] = utc_now,
        *,
        on_gate: Callable[[WakeDecision, Alert | None], None] | None = None,
        summary_hook: SummaryHook | None = None,
    ) -> None:
        self.meeting = meeting
        self.source = source
        self.store = store
        self.ai_checker = ai_checker
        self.dispatcher = dispatcher
        self._clock = clock_fn
        self._interval = settings.AI_CHECK_INTERVAL_S
        self._matcher = NameMatcher(meeting.display_name, meeting.nicknames)
        self._gate = NoiseGate(settings.CALL_COOLDOWN_S)
        self._on_gate = on_gate
        self._summary_hook = summary_hook
        self._window: deque[TranscriptLine] = deque()
        self._last_check_s = 0.0
        self.skipped_checks = 0
        self._alerts: list[Alert] = []
        self._deliveries: list[asyncio.Task[None]] = []
        self._stop_requested = asyncio.Event()
        self._stopped_locally = False
        self._task: asyncio.Task[None] | None = None

    def start(self) -> bool:
        """Reserve the ID before yielding to the event loop, including for HTTP starts."""
        meeting_id = self.meeting.meeting_id
        if self._task is not None or meeting_id in _running:
            return False
        _running[meeting_id] = self
        self._task = asyncio.create_task(self._execute(), name=f"meeting-{meeting_id}")
        return True

    async def run(self) -> None:
        if self.start() and self._task is not None:
            await self._task

    async def stop(self) -> None:
        self._stopped_locally = True
        self._stop_requested.set()
        if self._task is not None:
            await asyncio.shield(self._task)

    async def _stop_source(self) -> None:
        # Keep stop errors inside the same supervision as capture and writes.
        try:
            await self._stop_requested.wait()
        finally:
            await self.source.stop()

    async def _execute(self) -> None:
        meeting_id = self.meeting.meeting_id
        try:
            try:
                # Live admission comes from Vexa. Only /im-in records the user's arrival.
                if self.meeting.source_kind != "live":
                    live = await self.store.update_meeting(
                        meeting_id,
                        status="live",
                        joined_at=self._clock(),
                        ended_at=None,
                        error=None,
                    )
                    if live is None:
                        raise LookupError("Meeting no longer exists")
                    self.meeting = live
                await self._consume()
            finally:
                await self._finish_deliveries()

            if (
                self.meeting.source_kind == "live"
                and self.meeting.vexa_status == "failed"
                and not self._stopped_locally
            ):
                await self.store.update_meeting(
                    meeting_id,
                    status="failed",
                    error="The Vexa bot failed.",
                    ended_at=self._clock(),
                )
                return

            await self._end_meeting()
        except Exception as exc:
            logger.exception("Meeting %s failed", meeting_id)
            cause = exc
            while isinstance(cause, ExceptionGroup):
                cause = cause.exceptions[0]
            try:
                await self.store.update_meeting(
                    meeting_id, status="failed", error=str(cause), ended_at=self._clock()
                )
            except Exception:
                logger.exception("Could not save failed status for meeting %s", meeting_id)
        finally:
            _running.pop(meeting_id, None)

    async def _end_meeting(self) -> None:
        """Run the optional summary hook only after the transcript and alerts are saved."""
        fields: dict[str, object] = {}
        if self._summary_hook is not None:
            try:
                summary = await self._summary_hook(self.meeting, self.store)
                fields["summary"] = TypeAdapter(dict[str, JsonValue]).validate_python(summary)
                fields["summary_error"] = None
            except Exception as exc:  # noqa: BLE001 - A summary must never prevent completion.
                # Provider errors can contain private meeting text.
                fields["summary_error"] = f"Summary generation failed ({type(exc).__name__})"
                logger.warning(
                    "Meeting %s summary skipped (%s)", self.meeting.meeting_id, type(exc).__name__
                )
        await self.store.update_meeting(
            self.meeting.meeting_id, status="ended", ended_at=self._clock(), **fields
        )

    async def _finish_deliveries(self) -> None:
        results = await asyncio.gather(*self._deliveries, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result

    async def _consume(self) -> None:
        queue: asyncio.Queue[TranscriptLine | None] = asyncio.Queue(maxsize=25)
        # The writer outlives capture, even if stopping capture raises an exception.
        async with asyncio.TaskGroup() as tasks:
            writer = tasks.create_task(_write_batches(self.store, queue))
            try:
                unchecked = await self._read_lines(queue)
            finally:
                if not writer.done():
                    await queue.put(None)
                    await writer
        if unchecked:
            await self._check()

    async def _read_lines(self, queue: asyncio.Queue[TranscriptLine | None]) -> bool:
        unchecked = False
        async with asyncio.TaskGroup() as tasks:
            stopper = tasks.create_task(self._stop_source())
            try:
                # A failed history read must release a live bot just like a failed poll.
                self._alerts = await self.store.list_alerts(self.meeting.meeting_id)
                async for line in self.source.lines():
                    await queue.put(line)
                    self._window.append(line)
                    while self._window[0].end_s < line.end_s - WINDOW_SECONDS:
                        self._window.popleft()
                    unchecked = True
                    hit = self._matcher.match(line.text)
                    elapsed = line.end_s - self._last_check_s
                    if elapsed >= self._interval or (hit and hit.is_addressed and elapsed >= 5):
                        await self._check()
                        unchecked = False
            finally:
                self._stop_requested.set()
                # Even a synchronous failure can precede the stopper's first turn.
                # Wait here before the TaskGroup cancels its outstanding children.
                await stopper
        return unchecked

    async def _check(self) -> None:
        now_s = self._window[-1].end_s
        meeting = self.meeting
        user = await self.store.get_user(meeting.user_id)
        try:
            decisions = await self.ai_checker.check(
                display_name=meeting.display_name,
                nicknames=meeting.nicknames,
                rules=meeting.rules,
                window=list(self._window),
                last_check_s=self._last_check_s,
                alerts_sent=self._alerts.copy(),
                recent_thumbs_down=user.recent_thumbs_down[-10:],
            )
        except Exception as exc:  # noqa: BLE001 - Isolate all checker failures, including decoding.
            self.skipped_checks += 1
            logger.warning(
                "Meeting %s skipped AI check at %.2fs (%s)",
                meeting.meeting_id,
                now_s,
                type(exc).__name__,
            )
            decisions = []
        # A skipped window is consumed. Do not recheck it on every subsequent line.
        self._last_check_s = now_s
        # Each admitted alert affects cooldown and deduplication for the next item.
        for decision in decisions:
            alert = await self._admit(decision, now_s)
            if self._on_gate is not None:
                self._on_gate(decision, alert)

    async def _admit(self, decision: WakeDecision, now_s: float) -> Alert | None:
        admitted = self._gate.admit(decision, now_s, self._alerts)
        if admitted is None:
            return None
        alert = Alert(
            meeting_id=self.meeting.meeting_id,
            at_s=now_s,
            level=admitted.level,
            rule=admitted.rule,
            reason=admitted.reason,
            quote=admitted.quote,
        )
        await self.store.put_alert(alert)
        self._alerts.append(alert)
        if alert.level != "summary":
            self._deliveries.append(
                asyncio.create_task(self.dispatcher.dispatch(self.meeting, alert))
            )
        return alert
