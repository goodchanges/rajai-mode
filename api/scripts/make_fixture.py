"""Turn a local recording into a timed transcript replay fixture."""

import argparse
import json
import re
from collections.abc import Iterable
from pathlib import Path

from app.config import API_DIR, get_settings
from app.stt import Segment, transcribe_file


class FixtureLine(Segment):
    speaker: str


def build_prompt(names: str) -> str | None:
    parts = [name.strip() for name in names.split(",") if name.strip()]
    if not parts:
        return None
    primary = parts[0]
    nickname = f" ({parts[1]})" if len(parts) > 1 else ""
    roster = ", ".join([primary, *parts[2:]])
    return f"Meeting with {primary}{nickname}. Names: {roster}."


def merge_segments(segments: Iterable[Segment]) -> list[FixtureLine]:
    """Split only at segment boundaries, where Whisper supplies real timestamps."""
    lines: list[FixtureLine] = []
    words = 0
    for segment in segments:
        text = segment["text"].strip()
        if not text:
            continue
        start = segment["start_s"]
        end = segment["end_s"]
        if lines:
            previous = lines[-1]
            gap = round(start - previous["end_s"], 6)
            sentence_end = previous["text"].rstrip("\"'”’)]").endswith((".", "?", "!", "…"))
            if gap < 1.5 and not (words >= 8 and sentence_end):
                previous["text"] += " " + text
                previous["end_s"] = max(previous["end_s"], end)
                words += len(text.split())
                continue
        lines.append(FixtureLine(speaker="Speaker 1", text=text, start_s=start, end_s=end))
        words = len(text.split())
    return lines


def timestamp(seconds: float) -> str:
    minutes, seconds_part = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds_part:02d}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--names", default="", help="Your name, nickname, then other names")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+", args.name, flags=re.ASCII) or args.name in {".", ".."}:
        parser.error("Use a fixture name with letters, digits, dots, hyphens or underscores")
    audio = args.audio
    if not audio.is_file() and not audio.is_absolute():
        audio = API_DIR.parent / audio
    if not audio.is_file():
        parser.error(f"Audio file not found: {audio}")

    target = get_settings().FIXTURES_DIR / f"{args.name}.transcript.json"
    segments = transcribe_file(audio, build_prompt(args.names))
    lines = merge_segments(segments)
    if not lines:
        raise SystemExit("No speech detected. No fixture was written.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({"lines": lines}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Saved {len(lines)} lines to {target}")
    for line in lines:
        start = timestamp(line["start_s"])
        end = timestamp(line["end_s"])
        print(f"[{start}-{end}] {line['speaker']}: {line['text']}")


if __name__ == "__main__":
    main()
