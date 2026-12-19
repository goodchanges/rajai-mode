import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Protocol

from app.models import TranscriptLine


class TranscriptSource(Protocol):
    async def lines(self) -> AsyncIterator[TranscriptLine]: ...
    async def stop(self) -> None: ...


class BufferedSource(ABC):
    """One capture task per meeting, independent of the speed of the consumer."""

    def __init__(self, meeting_id: str) -> None:
        self.meeting_id = meeting_id
        self._queue: asyncio.Queue[TranscriptLine | None] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._stopped = False
        self._seq = 0

    def _emit(
        self,
        speaker: str,
        text: str,
        start_s: float,
        end_s: float,
        *,
        segment_id: str | None = None,
    ) -> None:
        line = TranscriptLine(
            meeting_id=self.meeting_id,
            seq=self._seq,
            speaker=speaker,
            text=text,
            start_s=start_s,
            end_s=end_s,
            segment_id=segment_id,
        )
        self._queue.put_nowait(line)
        self._seq += 1

    @abstractmethod
    async def _capture(self) -> None: ...

    async def lines(self) -> AsyncIterator[TranscriptLine]:
        if self._stopped:
            return
        if self._task is not None:
            raise RuntimeError("A transcript source supports one consumer")
        self._task = asyncio.create_task(self._capture())
        self._task.add_done_callback(lambda _: self._queue.put_nowait(None))
        try:
            while not self._stopped:
                item = await self._queue.get()
                if item is None:
                    # Propagate capture failures after draining any buffered lines.
                    if not self._stopped:
                        await self._task
                    break
                yield item
        finally:
            await self.stop()

    async def stop(self) -> None:
        if not self._stopped:
            self._stopped = True
            if self._task is not None:
                self._task.cancel()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)
