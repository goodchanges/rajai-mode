import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import bedrock
from app.config import Settings
from scripts import eval_wake


@pytest.fixture
def sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mock:
    settings = Settings(_env_file=None, FIXTURES_DIR=tmp_path, BEDROCK_FAST_MODEL_ID="original")
    monkeypatch.setattr(eval_wake, "get_settings", lambda: settings)
    monkeypatch.setattr(bedrock, "_model_modes", {})
    client = Mock()
    monkeypatch.setattr(bedrock, "_client", lambda: client)
    data = {
        "config": {
            "display_name": "Marie",
            "rules": [{"text": "Track deadlines", "level": "call"}],
        },
        "transcript": {
            "lines": [
                {"speaker": "Sam", "text": "New deadline Friday.", "start_s": 10, "end_s": 15}
            ]
        },
        "expected": {
            "must_wake": [{"id": "date", "phrase": "new deadline Frday", "level": "call"}],
            "must_not_wake": [],
        },
    }
    for name, content in data.items():
        (tmp_path / f"sample.{name}.json").write_text(json.dumps(content), encoding="utf-8")
    return client.converse


def response(wake: bool, auto: bool = False) -> dict[str, object]:
    decision = {
        "wake": wake,
        "level": "notify" if auto else "call",
        "rule": "auto: work decision" if auto else "Track deadlines",
        "quote": "New deadline Friday.",
        "reason": "Your deadline changed.",
    }
    output = {"decisions": [decision] if wake else []}
    block = {"toolUse": {"name": "report_decisions", "input": output}}
    return {
        "usage": {"inputTokens": 100, "outputTokens": 10},
        "output": {"message": {"content": [block]}},
    }


async def test_run_isolation_override_and_totals(
    sample: Mock, capsys: pytest.CaptureFixture
) -> None:
    sample.side_effect = [response(False), response(True)]
    code = await eval_wake.evaluate("sample", auto=False, runs=2, model="test-nova-lite")
    assert code == 1
    report = capsys.readouterr().out
    assert "Run 1: caught 0/1" in report and "Run 2: caught 1/1" in report
    assert "Total: caught 1/2, level correct 1/2, false alarms 0, extras 0" in report
    assert "Bedrock calls 2, input tokens 200, output tokens 20, estimated cost $0.000018" in report
    assert "CAUGHT by quote" in report
    assert "MISS date at check 15.00s | The model returned an empty list." in report
    assert ">> [00:10] Sam: New deadline Friday." in report
    assert 'Raw tool output\n{"decisions": []}' in report
    assert "NoiseGate received no decisions." in report
    assert eval_wake.get_settings().BEDROCK_FAST_MODEL_ID == "original"
    for call in sample.call_args_list:
        assert call.kwargs["modelId"] == "test-nova-lite"
        prompt = call.kwargs["messages"][0]["content"][0]["text"]
        assert "Track deadlines" in prompt and '"alerts_sent": []' in prompt


async def test_auto_removes_rules_and_level_mismatch_is_not_failure(
    sample: Mock, capsys: pytest.CaptureFixture
) -> None:
    sample.return_value = response(True, auto=True)
    assert await eval_wake.evaluate("sample", auto=True, runs=1, model=None) == 0
    prompt = sample.call_args.kwargs["messages"][0]["content"][0]["text"]
    assert '"mode": "auto"' in prompt and '"rules": []' in prompt
    assert "Track deadlines" not in prompt
    assert "level correct 0/1" in capsys.readouterr().out


async def test_missing_phrase_stops_before_bedrock(tmp_path: Path, sample: Mock) -> None:
    (tmp_path / "sample.transcript.json").write_text('{"lines":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="new deadline Frday"):
        await eval_wake.evaluate("sample", auto=False, runs=1, model=None)
    sample.assert_not_called()


async def test_runtime_failure_aborts_subsequent_runs(
    sample: Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    sample.side_effect = RuntimeError("Service unavailable")
    with pytest.raises(RuntimeError, match="skipped 1 AI check"):
        await eval_wake.evaluate("sample", auto=False, runs=2, model=None)
    sample.assert_called_once()
    report = capsys.readouterr().out
    assert "MISSED" not in report and "Run 2/2" not in report


async def test_two_same_window_calls_score_before_cooldown(
    sample: Mock, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    def write(part: str, data: dict[str, object]) -> None:
        (tmp_path / f"sample.{part}.json").write_text(json.dumps(data), encoding="utf-8")

    rules = ["Track deadlines", "Track funding"]
    quotes = ["New deadline Friday.", "Funding approved."]
    write(
        "config", {"display_name": "Marie", "rules": [{"text": r, "level": "call"} for r in rules]}
    )
    write(
        "transcript",
        {
            "lines": [
                {"text": quotes[0], "start_s": 10, "end_s": 12},
                {"text": quotes[1], "start_s": 13, "end_s": 15},
            ]
        },
    )
    write(
        "expected",
        {
            "must_wake": [
                {"id": rule, "phrase": quote, "level": "call"}
                for rule, quote in zip(rules, quotes, strict=True)
            ],
            "must_not_wake": [],
        },
    )
    items = [
        {"wake": True, "level": "call", "rule": rule, "quote": quote, "reason": "News."}
        for rule, quote in zip(rules, quotes, strict=True)
    ]
    items.insert(1, {**items[0], "quote": "Fabricated evidence"})
    sample.return_value = {
        "usage": {"inputTokens": 1000, "outputTokens": 100},
        "output": {
            "message": {
                "content": [
                    {"toolUse": {"name": "report_decisions", "input": {"decisions": items}}}
                ]
            }
        },
    }
    assert await eval_wake.evaluate("sample", auto=False, runs=1, model="test-nova-lite") == 0
    report = capsys.readouterr().out
    assert "Total: caught 2/2, level correct 2/2" in report
    assert "downgraded by cooldown 1" in report
    assert "$0.021168/hour" in report
    sample.assert_called_once()


async def test_rule_override_cannot_hide_a_wrong_model_level(
    sample: Mock, capsys: pytest.CaptureFixture
) -> None:
    item = {
        "wake": True,
        "level": "notify",
        "rule": "Track deadlines",
        "reason": "New date.",
        "quote": "New deadline Friday.",
    }
    block = {"toolUse": {"name": "report_decisions", "input": {"decisions": [item]}}}
    sample.return_value = {"output": {"message": {"content": [block]}}}
    assert await eval_wake.evaluate("sample", auto=False, runs=1, model=None) == 0
    report = capsys.readouterr().out
    assert "level correct 0/1" in report
    assert "rule enforced call" in report and "downgraded by cooldown 0" in report


async def test_miss_shows_rejected_and_suppressed_items_separately(
    sample: Mock, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    lines = [
        {"text": "First milestone moved.", "start_s": 9, "end_s": 15},
        {"text": "New deadline Friday.", "start_s": 25, "end_s": 30},
    ]
    (tmp_path / "sample.transcript.json").write_text(json.dumps({"lines": lines}), encoding="utf-8")

    def output(*quotes: str) -> dict[str, object]:
        items = [
            {
                "wake": True,
                "level": "call",
                "rule": "Track deadlines",
                "reason": "News.",
                "quote": q,
            }
            for q in quotes
        ]
        block = {"toolUse": {"name": "report_decisions", "input": {"decisions": items}}}
        return {"output": {"message": {"content": [block]}}}

    sample.side_effect = [
        output("First milestone moved."),
        output("Made up", "New deadline Friday."),
    ]
    assert await eval_wake.evaluate("sample", auto=False, runs=1, model=None) == 1
    report = capsys.readouterr().out
    prompt = sample.call_args.kwargs["messages"][0]["content"][0]["text"]
    assert prompt.split("\nTranscript:\n")[1] in report
    assert "validation skipped item 1 (quote not found in new speech)" in report
    assert "NoiseGate item 2 | suppressed call" in report
    assert '"quote": "Made up"' in report


@pytest.mark.parametrize("missing, expected_exit", [("budget", 0), ("task", 1)])
async def test_practice_auto_requires_specific_moments_in_every_run(
    sample: Mock, tmp_path: Path, missing: str, expected_exit: int
) -> None:
    # Spacing of 60 seconds keeps the assignment windows disjoint in this test.
    names = ["budget", "update", "deadline", "task"]
    quotes = ["Funding approved.", "Marie, status?", "Shipping tomorrow.", "Marie, fix checkout."]
    targets, lines, outputs = [], [], []
    for i, (name, quote) in enumerate(zip(names, quotes, strict=True), 1):
        targets.append({"id": name, "level": "notify", "phrase": quote})
        lines.append({"start_s": 60 * i - 1, "end_s": 60 * i, "text": quote})
        item = {"wake": True, "level": "notify", "rule": name, "quote": quote, "reason": name}
        batch = [] if name == missing else [item]
        block = {"toolUse": {"name": "report_decisions", "input": {"decisions": batch}}}
        outputs.append({"output": {"message": {"content": [block]}}})
    for part, data in {
        "transcript": {"lines": lines},
        "expected": {"must_wake": targets, "must_not_wake": []},
        "config": {"display_name": "Marie"},
    }.items():
        (tmp_path / f"practice.{part}.json").write_text(json.dumps(data), encoding="utf-8")
    sample.side_effect = outputs * 2
    assert await eval_wake.evaluate("practice", auto=True, runs=2, model=None) == expected_exit
    assert sample.call_count == 8
