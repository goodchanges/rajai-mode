"""Buffered polling of the Vexa v0.12.28 transcript for one live meeting."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, Field, FiniteFloat, ValidationError

from app.models import Meeting, utc_now
from app.sources.base import BufferedSource
from app.store.base import Store
from app.vexa_client import VexaClient, VexaError

logger = logging.getLogger(f"uvicorn.{__name__}")

STATUS_POLL_S = 5.0
STOP_GRACE_S = 3.0
ADMISSION_TIMEOUT_S = 10 * 60
RETRY_WINDOW_S = 60.0
TERMINAL = {"completed", "failed"}


# vendor/vexa/core/meetings/services/meeting-api/src/meeting_api/collector/adapters.py
# :301-314,377-395,429-472 merges persisted and mutable segments into each snapshot.
class _Segment(BaseModel):
    segment_id: str | None = Field(default=None, coerce_numbers_to_str=True)
    start: FiniteFloat
    end: FiniteFloat
    text: str
    speaker: str | None = None


class VexaLiveSource(BufferedSource):
    def __init__(
        self,
        meeting: Meeting,
        vexa_client: VexaClient,
        poll_s: float = 2.0,
        *,
        store: Store | None = None,
        leave_on_stop: bool = False,
    ) -> None:
        super().__init__(meeting.meeting_id)
        if not meeting.platform or not meeting.native_meeting_id:
            raise ValueError("Live capture needs a Vexa platform and native meeting ID")
        self._room = (meeting.platform, meeting.native_meeting_id)
        self._meeting = meeting
        self._client = vexa_client
        self._poll_s = poll_s
        self._store = store
        self._finish = asyncio.Event()
        self._lobby: asyncio.Timeout | None = None
        self._leave_on_stop = leave_on_stop
        self._leave_lock = asyncio.Lock()
        self._leave_attempted = False
        self._seen: set[str | tuple[float, str]] = set()

    async def _restore(self) -> None:
        if self._store is None or self._meeting.t0 is None:
            return
        # Snapshots include earlier lines. Resume after the last *persisted* line so
        # a restart neither repeats it nor loses anything that was still buffered.
        while page := await self._store.get_transcript(self.meeting_id, after_seq=self._seq - 1):
            for line in page:
                self._seen.add(line.segment_id or (line.start_s, line.text))
            self._seq = page[-1].seq + 1

    async def _fetch(self) -> None:
        snapshot, status = await self._client.get_transcript_snapshot(*self._room)
        # collector/adapters.py:454-466 returns status with the segments. Admission
        # must survive a disconnect before the next separate status poll.
        if status:
            await self._update_status(status)
        try:
            completed = [
                _Segment.model_validate(item) for item in snapshot if item.get("completed") is True
            ]
        except ValidationError:
            raise VexaError("Vexa returned an invalid completed segment.") from None
        if not completed:
            return
        completed.sort(key=lambda seg: seg.start)
        # vendor/vexa/core/meetings/services/bot/src/pipeline.ts:124-132,179-184,213-228
        # uses epoch seconds. A draft can move, so only confirmed speech anchors the clock.
        t0 = self._meeting.t0
        if t0 is None:
            t0 = self._meeting.t0 = completed[0].start
            if self._store is not None:
                await self._store.update_meeting(self.meeting_id, t0=t0)
        for seg in completed:
            # A late confirmation from an overlapping speaker can predate the anchor.
            start_s = round(seg.start - t0, 6)
            key = seg.segment_id or (start_s, seg.text)
            if key in self._seen:
                continue
            self._seen.add(key)
            self._emit(
                seg.speaker or "Speaker 1",
                seg.text,
                max(0.0, start_s),
                max(0.0, start_s, round(seg.end - t0, 6)),
                segment_id=seg.segment_id,
            )

    async def _update_status(self, status: str | None = None) -> str:
        # vendor/vexa/docs/docs/api/meetings.mdx:69-77. Keep the lobby visible
        # as joining until Vexa confirms admission. The runner owns the final state.
        if status is None:
            status = await self._client.get_meeting_status(*self._room)
        meeting = self._meeting
        if status != meeting.vexa_status or (status == "active" and meeting.status != "live"):
            logger.info("Meeting %s Vexa status=%s", self.meeting_id, status)
            meeting.vexa_status = status
            # Start the clock once per lobby stay, including when the transcript
            # notices admission before the next separate status poll.
            if self._lobby is not None:
                deadline = None
                if status == "awaiting_admission" and meeting.status != "live":
                    deadline = asyncio.get_running_loop().time() + ADMISSION_TIMEOUT_S
                self._lobby.reschedule(deadline)
            fields: dict[str, object] = {"vexa_status": status}
            if status == "active" and meeting.status != "live":
                meeting.status = "live"
                meeting.status_since = utc_now()
                logger.info("Meeting %s status=live", self.meeting_id)
                fields.update(status=meeting.status, status_since=meeting.status_since)
            elif status == "failed" and meeting.status == "live":
                logger.warning("Meeting %s Vexa reported failure after admission", self.meeting_id)
            if self._store is not None:
                await self._store.update_meeting(self.meeting_id, **fields)
        return status

    async def _capture(self) -> None:
        await self._restore()
        try:
            await self._poll()
        except VexaError as exc:
            if self._meeting.status != "live":
                raise
            logger.warning("Meeting %s Vexa poll failed: %s", self.meeting_id, exc)
            if self._leave_on_stop:
                await self.leave()

        # An admitted bot may disappear before any of these requests finish.
        # End the stream normally so the runner drains everything already captured.
        if self._leave_attempted and self._meeting.vexa_status in {"active", "stopping"}:
            await self._wait_for_flush()
        try:
            await self._fetch()
        except VexaError as exc:
            if self._meeting.status != "live":
                raise
            logger.warning("Meeting %s final Vexa fetch failed: %s", self.meeting_id, exc)

    async def _wait(self, seconds: float) -> None:
        # A local stop must interrupt both normal polling and retry backoff.
        try:
            async with asyncio.timeout(seconds):
                await self._finish.wait()
        except TimeoutError:
            pass

    async def _read(self, read: Callable[[], Awaitable[object]]) -> None:
        # Bound the entire outage, including any HTTP request still in flight.
        window = asyncio.timeout(None)
        delay = 1.0
        try:
            async with window:
                while not self._finish.is_set():
                    try:
                        await read()
                    except VexaError as exc:
                        if (
                            self._meeting.status != "live"
                            or self._meeting.vexa_status in TERMINAL
                            or self._leave_attempted
                        ):
                            raise
                        if window.when() is None:
                            window.reschedule(asyncio.get_running_loop().time() + RETRY_WINDOW_S)
                        logger.warning(
                            "Meeting %s Vexa poll error (%s), retrying in %.1fs",
                            self.meeting_id,
                            exc,
                            delay,
                        )
                        await self._wait(delay)
                        delay = min(delay * 2, 10.0)
                    else:
                        if window.when() is not None:
                            logger.info("Meeting %s Vexa polling recovered", self.meeting_id)
                        return
        except TimeoutError:
            if not window.expired():
                raise
            raise VexaError(f"Vexa retries exhausted after {RETRY_WINDOW_S:g}s.") from None

    async def _poll(self) -> None:
        loop = asyncio.get_running_loop()
        next_poll = next_status = loop.time()
        waiting = (
            self._meeting.vexa_status == "awaiting_admission" and self._meeting.status != "live"
        )
        self._lobby = asyncio.timeout(ADMISSION_TIMEOUT_S if waiting else None)
        try:
            async with self._lobby:
                while not self._finish.is_set():
                    if loop.time() >= next_poll:
                        await self._read(self._fetch)
                        next_poll = loop.time() + self._poll_s
                    if self._finish.is_set() or self._meeting.vexa_status in TERMINAL:
                        return
                    if loop.time() >= next_status:
                        await self._read(self._update_status)
                        if self._meeting.vexa_status in TERMINAL:
                            return
                        next_status = loop.time() + STATUS_POLL_S
                    await self._wait(min(next_poll, next_status) - loop.time())
        except TimeoutError:
            if not self._lobby.expired():
                raise
            logger.warning("Meeting %s Vexa admission timed out", self.meeting_id)
            await self.leave(best_effort=True)
            raise VexaError("The host didn't let the notetaker in.") from None
        finally:
            self._lobby = None

    async def _wait_for_flush(self) -> None:
        # Under vendor/vexa/core/meetings/services, meeting-api/src/meeting_api/
        # lifecycle/stop_router.py:219-229,298-324 returns "stopping" before
        # bot/src/orchestrator.ts:387-405 finishes publishing the last speech.
        try:
            async with asyncio.timeout(STOP_GRACE_S):
                while await self._update_status() == "stopping":
                    await asyncio.sleep(0.25)
        except TimeoutError:
            logger.warning("Meeting %s timed out waiting for Vexa to flush", self.meeting_id)
        except VexaError as exc:
            logger.warning("Meeting %s Vexa flush failed: %s", self.meeting_id, exc)

    async def leave(self, *, best_effort: bool = False) -> None:
        """Ask the bot to leave once, whether initiated by HTTP or by runner cleanup."""
        async with self._leave_lock:
            if self._leave_attempted or self._meeting.vexa_status in TERMINAL:
                return
            try:
                await self._client.stop_bot(*self._room)
            except VexaError as exc:
                if self._meeting.status != "live" and not best_effort:
                    raise
                logger.warning("Meeting %s Vexa stop failed: %s", self.meeting_id, exc)
            self._leave_attempted = True

    async def stop(self) -> None:
        # On shutdown or a polling error, the API still owns the bot. Let lines()
        # drain the final snapshot instead of cancelling the buffered capture task.
        try:
            if self._leave_on_stop:
                await self.leave()
        finally:
            self._finish.set()
            if self._task is not None:
                await asyncio.gather(self._task, return_exceptions=True)
