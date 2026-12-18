import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from faster_whisper.audio import decode_audio

from app import stt
from app.config import Settings
from app.stt import Segment
from scripts import make_fixture


def test_local_decoder_compatibility(tmp_path: Path) -> None:
    # Exercise the actual faster-whisper/PyAV interface without loading any model.
    audio = tmp_path / "silence.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(bytes(3_200))
    assert len(decode_audio(str(audio), sampling_rate=16_000)) == 1_600


def test_names_prompt() -> None:
    assert make_fixture.build_prompt(" Ayush, Ayu, Priya, Ayushman ") == (
        "Meeting with Ayush (Ayu). Names: Ayush, Priya, Ayushman."
    )
    assert make_fixture.build_prompt("Sam") == "Meeting with Sam. Names: Sam."
    assert make_fixture.build_prompt("") is None


def test_merge_uses_cumulative_word_count_and_real_times() -> None:
    segments = [
        Segment(start_s=0.3, end_s=1.1, text="  Are you ready?"),
        Segment(start_s=1.2, end_s=3.0, text=" Yes, we can start now. "),
        Segment(start_s=3.1, end_s=4.0, text="Thanks!"),
    ]
    assert make_fixture.merge_segments(segments) == [
        {
            "speaker": "Speaker 1",
            "text": "Are you ready? Yes, we can start now.",
            "start_s": 0.3,
            "end_s": 3.0,
        },
        {"speaker": "Speaker 1", "text": "Thanks!", "start_s": 3.1, "end_s": 4.0},
    ]


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("One two three four five six seven.", 1),
        ("One two three four five six seven eight", 1),
        ("One two three four five six seven eight,", 1),
        ("One two three four five six seven eight?", 2),
        ("One two three four five six seven eight!”", 2),
    ],
)
def test_sentence_boundary(text: str, count: int) -> None:
    segments = [
        Segment(start_s=1, end_s=2, text=text),
        Segment(start_s=2, end_s=3, text="Next."),
    ]
    assert len(make_fixture.merge_segments(segments)) == count


@pytest.mark.parametrize(("gap", "count"), [(1.49, 1), (1.5, 2), (2.0, 2)])
def test_gap_alone_can_split_short_lines(gap: float, count: int) -> None:
    segments = [
        Segment(start_s=0, end_s=0.8, text="Hello"),
        Segment(start_s=1, end_s=1.5, text=" "),
        Segment(start_s=0.8 + gap, end_s=4, text="again."),
    ]
    lines = make_fixture.merge_segments(segments)
    assert len(lines) == count
    assert lines[0]["start_s"] == 0
    assert lines[-1]["end_s"] == 4
    assert make_fixture.merge_segments([]) == []


def test_cpu_transcription_caches_model_without_loading_weights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, WHISPER_MODEL="small.en", WHISPER_COMPUTE_TYPE="int8")
    monkeypatch.setattr(stt, "get_settings", lambda: settings)
    factory = Mock()
    factory.return_value.transcribe.return_value = (
        [SimpleNamespace(text=" Hello ", start=0.5, end=1.25)],
        None,
    )
    monkeypatch.setattr(stt, "WhisperModel", factory)
    stt._get_model.cache_clear()
    try:
        for _ in range(2):
            assert stt.transcribe_file("test.m4a", "Names: Sam.") == [
                {"text": "Hello", "start_s": 0.5, "end_s": 1.25}
            ]
        factory.assert_called_once_with("small.en", device="cpu", compute_type="int8")
        factory.return_value.transcribe.assert_called_with(
            "test.m4a", language="en", vad_filter=True, beam_size=5, initial_prompt="Names: Sam."
        )
    finally:
        stt._get_model.cache_clear()


def test_local_cli_writes_replay_format_and_prints_all_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    audio = tmp_path / "sample.m4a"
    audio.touch()
    settings = Settings(_env_file=None, FIXTURES_DIR=tmp_path)
    monkeypatch.setattr(make_fixture, "get_settings", lambda: settings)
    transcribe = Mock(
        return_value=[
            Segment(text=f"Line {i}", start_s=60 + 3 * i, end_s=61 + 3 * i) for i in range(16)
        ]
    )
    monkeypatch.setattr(make_fixture, "transcribe_file", transcribe)
    monkeypatch.setattr(
        sys,
        "argv",
        ["make_fixture", str(audio), "--name", "sample", "--names", "Ayush,Ayu,Priya,Ayushman"],
    )
    make_fixture.main()
    transcribe.assert_called_once_with(
        audio, "Meeting with Ayush (Ayu). Names: Ayush, Priya, Ayushman."
    )
    data = json.loads((tmp_path / "sample.transcript.json").read_text(encoding="utf-8"))
    assert data["lines"] == [
        dict(segment, speaker="Speaker 1") for segment in transcribe.return_value
    ]
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 17
    assert printed[-1] == "[01:45-01:46] Speaker 1: Line 15"
