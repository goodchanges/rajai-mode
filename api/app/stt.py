"""Local English speech recognition for replay fixtures."""

from functools import lru_cache
from pathlib import Path
from typing import TypedDict

from faster_whisper import WhisperModel

from app.config import get_settings


class Segment(TypedDict):
    text: str
    start_s: float
    end_s: float


@lru_cache(maxsize=1)
def _get_model() -> WhisperModel:
    settings = get_settings()
    return WhisperModel(
        settings.WHISPER_MODEL, device="cpu", compute_type=settings.WHISPER_COMPUTE_TYPE
    )


def transcribe_file(path: str | Path, initial_prompt: str | None = None) -> list[Segment]:
    segments, _ = _get_model().transcribe(
        str(path), language="en", vad_filter=True, beam_size=5, initial_prompt=initial_prompt
    )
    return [
        Segment(text=segment.text.strip(), start_s=segment.start, end_s=segment.end)
        for segment in segments
        if segment.text.strip()
    ]
