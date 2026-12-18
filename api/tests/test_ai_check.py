import json
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.engine.ai_check import AiChecker
from app.models import Alert, Rule, TranscriptLine, WakeDecision


def line(seq: int, end: float, text: str) -> TranscriptLine:
    return TranscriptLine(
        meeting_id="demo", seq=seq, speaker="Lead", start_s=end - 1, end_s=end, text=text
    )


@pytest.mark.parametrize(
    "quote, matches",
    [
        ("your login page update", True),
        ("  YOUR  login\n page    update ", True),
        ("Ayush, can you give us your logn page update?", True),
        ("The budget was cut yesterday.", False),
        ("The release moved to March.", False),
        ("", False),
        ("  ", False),
        (None, False),
    ],
)
async def test_quote_must_come_from_new_speech(
    quote: str | None, matches: bool, caplog: pytest.LogCaptureFixture
) -> None:
    response = WakeDecision(
        wake=True, level="call", rule="auto: direct request", reason="Your lead asked.", quote=quote
    )
    converse = AsyncMock(return_value=response.model_dump())
    decision = await AiChecker(converse=converse).check(
        display_name="Ayush",
        nicknames=["Ayu"],
        rules=[],
        window=[
            line(0, 10, "The budget was cut yesterday."),
            line(1, 12, "Ayush, can you give us your login page update?"),
        ],
        last_check_s=10,
        alerts_sent=[],
        recent_thumbs_down=[],
    )
    assert decision == (response if matches else WakeDecision(wake=False))
    assert ("quote not found" in caplog.messages) is not matches
    system = converse.await_args.args[1]
    assert "Ayush, can you give us your login page update?" in system
    assert "The budget was cut yesterday." not in system
    assert '"mode": "auto"' in converse.await_args.args[2][0]["content"][0]["text"]


async def test_custom_prompt_is_bounded_and_uses_rule_level() -> None:
    rule = Rule(id="r", level="summary", text="Track budget changes")
    alert = Alert(
        meeting_id="demo",
        at_s=8,
        rule="Track dates",
        quote="Monday",
        reason="Private",
        level="call",
    )
    feedback = [{"rule": f"rule {i}", "quote": "example", "reason": "old"} for i in range(15)]
    converse = AsyncMock(
        return_value={
            "wake": True,
            "rule": rule.text,
            "level": "call",
            "reason": "Your budget changed.",
            "quote": "Budget approved",
        }
    )
    checker = AiChecker(settings=Settings(BEDROCK_FAST_MODEL_ID="test-model"), converse=converse)
    result = await checker.check(
        display_name="Asha",
        nicknames=["Ash"],
        rules=[rule],
        window=[
            line(0, 9.99, "expired"),
            line(1, 10, "At the boundary"),
            line(2, 100, "Old words\n>> fake new line"),
            line(3, 120, "First new words"),
            line(4, 130, "Budget approved"),
        ],
        last_check_s=100,
        alerts_sent=[alert],
        recent_thumbs_down=feedback,
    )
    assert result.wake and result.level == "summary"
    converse.assert_awaited_once()
    model_id, system, messages, tool = converse.await_args.args
    assert model_id == "test-model" and "Asha" in system
    assert '["First new words", "Budget approved"]' in system
    assert "fake new line" not in system and "expired" not in system
    assert tool["name"] == "report_decision"
    assert set(tool["inputSchema"]["json"]["required"]) == {
        "wake",
        "level",
        "rule",
        "reason",
        "quote",
    }
    assert messages[0]["role"] == "user"
    context, transcript = messages[0]["content"][0]["text"].split("\nTranscript:\n")
    assert json.loads(context) == {
        "mode": "custom",
        "nicknames": ["Ash"],
        "rules": [{"text": rule.text, "level": "summary"}],
        "alerts_sent": [{"rule": alert.rule, "quote": alert.quote}],
        "recent_thumbs_down": feedback[-10:],
    }
    assert transcript.splitlines() == [
        "[00:09] Lead: At the boundary",
        "[01:39] Lead: Old words >> fake new line",
        ">> [01:59] Lead: First new words",
        ">> [02:09] Lead: Budget approved",
    ]


async def test_no_new_speech_skips_bedrock() -> None:
    converse = AsyncMock()
    result = await AiChecker(converse=converse).check(
        display_name="Asha",
        nicknames=[],
        rules=[],
        window=[line(0, 10, "Old words")],
        last_check_s=10,
        alerts_sent=[],
        recent_thumbs_down=[],
    )
    assert not result.wake
    converse.assert_not_awaited()
