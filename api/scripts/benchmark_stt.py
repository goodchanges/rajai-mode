"""Time local speech windows using Vexa v0.12.28's CPU worker defaults."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
RATE = 16000


def measure(model: WhisperModel, pcm: np.ndarray, prompt: str | None = None) -> tuple[float, str]:
    # core/meetings/services/transcription/src/transcription/main.py:82-100,529-551.
    start = perf_counter()
    segments, _ = model.transcribe(
        pcm,
        language="en",
        task="transcribe",
        initial_prompt=prompt,
        temperature=0.0,
        beam_size=5,
        best_of=5,
        compression_ratio_threshold=1.8,
        log_prob_threshold=-1.0,
        no_speech_threshold=0.6,
        condition_on_previous_text=False,
        prompt_reset_on_temperature=0.3,
        repetition_penalty=1.1,
        no_repeat_ngram_size=3,
        vad_filter=True,
        vad_parameters={
            "threshold": 0.5,
            "min_silence_duration_ms": 160,
            "max_speech_duration_s": 15.0,
        },
        word_timestamps=True,
    )
    # The generator does the inference. Include all of it in the timer.
    text = " ".join(segment.text.strip() for segment in segments)
    return perf_counter() - start, text


def run(name: str, audio: np.ndarray, hints: str) -> None:
    model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=2)
    warmup, _ = measure(model, audio[90 * RATE : 92 * RATE])
    print(f"{name} warm-up {warmup:.3f}s (excluded)")
    times: list[float] = []
    # Teams submits the unconfirmed buffer every 2s, skipping near-silent windows.
    for start in range(0, len(audio) // RATE - 1, 2):
        pcm = audio[start * RATE : (start + 2) * RATE]
        if np.sqrt(np.mean(pcm**2)) < 0.0025:
            continue
        elapsed, text = measure(model, pcm)
        times.append(elapsed)
        if 88 <= start <= 102:
            print(f"{start}-{start + 2}s {elapsed:.3f}s {text}")
    if not times:
        raise ValueError("No full non-silent windows in practice.m4a")
    print(
        f"{name} n={len(times)} mean={np.mean(times):.3f}s "
        f"median={np.median(times):.3f}s p95={np.percentile(times, 95):.3f}s "
        f"max={max(times):.3f}s over_3s={sum(t >= 3 for t in times)}"
    )
    # Probe longer overlapping requests separately, including the two login-page lines.
    for start, end in [(86, 90), (86, 92), (86, 94), (86, 96), (98, 104), (76, 106)]:
        elapsed, text = measure(model, audio[start * RATE : end * RATE])
        excerpt = text if end - start <= 10 else "(timing only)"
        print(f"{start}-{end}s {elapsed:.3f}s {excerpt}")
    for prompt in [None, hints]:
        for start, end in [(37, 45), (86, 96), (134, 142)]:
            elapsed, text = measure(model, audio[start * RATE : end * RATE], prompt)
            print(f"names={bool(prompt)} {start}-{end}s {elapsed:.3f}s {text}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", default=["base.en", "small.en"])
    config = json.loads((FIXTURES / "practice.config.json").read_text(encoding="utf-8"))
    hints = ", ".join([config["display_name"], *config["nicknames"]])
    audio = decode_audio(str(FIXTURES / "practice.m4a"), sampling_rate=RATE)
    print(f"Practice duration {len(audio) / RATE:.3f}s. CPU int8, 2 threads, 16 kHz mono.")
    for name in parser.parse_args().models:
        run(name, audio, hints)


if __name__ == "__main__":
    main()
