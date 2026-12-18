import asyncio
import json
import math
from pathlib import Path

from app.sources.base import BufferedSource


class TranscriptFileSource(BufferedSource):
    def __init__(self, meeting_id: str, path: str | Path, speed: float = 1.0) -> None:
        super().__init__(meeting_id)
        if speed < 0 or not math.isfinite(speed):
            raise ValueError("Transcript replay speed must be finite and non-negative")
        self.path = Path(path)
        self.speed = speed

    async def _capture(self) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        raw = await asyncio.to_thread(self.path.read_text, encoding="utf-8")
        for item in json.loads(raw)["lines"]:
            end_s = float(item["end_s"])
            if self.speed:
                delay = started + end_s / self.speed - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
            self._emit(item.get("speaker") or "Speaker 1", item["text"], item["start_s"], end_s)
