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
    block = {"toolUse": {"name": "report_decision", "input": decision}}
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


async def test_runtime_failure_aborts_subsequent_runs(sample: Mock) -> None:
    sample.side_effect = RuntimeError("Service unavailable")
    with pytest.raises(RuntimeError, match="Service unavailable"):
        await eval_wake.evaluate("sample", auto=False, runs=2, model=None)
    sample.assert_called_once()
