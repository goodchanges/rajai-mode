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
    converse = AsyncMock(return_value={"decisions": [response.model_dump()]})
    decisions = await AiChecker(converse=converse).check(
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
    assert decisions == ([response] if matches else [])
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
    decision = {
        "wake": True,
        "rule": rule.text,
        "level": "call",
        "reason": "Your budget changed.",
        "quote": "Budget approved",
    }
    converse = AsyncMock(return_value={"decisions": [decision]})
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
    assert len(result) == 1 and result[0].wake and result[0].level == "summary"
    converse.assert_awaited_once()
    model_id, system, messages, tool = converse.await_args.args
    assert model_id == "test-model" and "Asha" in system
    assert '["First new words", "Budget approved"]' in system
    assert "fake new line" not in system and "expired" not in system
    assert tool["name"] == "report_decisions"
    schema = tool["inputSchema"]["json"]
    assert schema["required"] == ["decisions"]
    array = schema["properties"]["decisions"]
    assert array["type"] == "array" and array["maxItems"] == 3
    item = array["items"]
    assert item["type"] == "object"
    assert set(item["required"]) == {
        "wake",
        "level",
        "rule",
        "reason",
        "quote",
    }
    assert item["properties"]["wake"]["type"] == "boolean"
    assert set(item["properties"]["level"]["enum"]) == {"call", "notify", "summary", None}
    for field in ("level", "rule", "reason", "quote"):
        assert set(item["properties"][field]["type"]) == {"string", "null"}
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
    assert result == []
    converse.assert_not_awaited()


async def check_items(items: list[object]) -> list[WakeDecision]:
    converse = AsyncMock(return_value={"decisions": items})
    result = await AiChecker(converse=converse).check(
        display_name="Asha",
        nicknames=[],
        rules=[
            Rule(id="a", text="Report budget changes", level="notify"),
            Rule(id="b", text="Report schedule changes", level="call"),
            Rule(id="c", text="Report assignments", level="notify"),
            Rule(id="d", text="Track reviews", level="summary"),
        ],
        window=[
            line(0, 10, "Launch is next month."),
            line(1, 12, "Our costs doubled."),
            line(2, 14, "Launch is tomorrow."),
            line(3, 16, "Asha, take the new ticket."),
            line(4, 18, "Review approved."),
        ],
        last_check_s=10,
        alerts_sent=[],
        recent_thumbs_down=[],
    )
    converse.assert_awaited_once()
    return result


def item(rule: str, quote: str, level: str = "notify") -> dict[str, object]:
    return {
        "wake": True,
        "rule": rule,
        "level": level,
        "reason": "Your work changed.",
        "quote": quote,
    }


@pytest.mark.parametrize(
    "invalid",
    [
        item("Report schedule changes", "Launch is next month."),  # Context only.
        item("An unknown rule", "Our costs doubled."),
        item("Track reviews", "Review approved.", "invalid level"),
        WakeDecision(wake=False).model_dump(),
    ],
)
async def test_bad_item_does_not_erase_or_reorder_other_moments(invalid: dict[str, object]) -> None:
    first = item("Report budget changes", "Our costs doubled.")
    second = item("Report schedule changes", "Launch is tomorrow.", "call")
    decisions = await check_items([first, invalid, second])
    assert decisions == [WakeDecision.model_validate(first), WakeDecision.model_validate(second)]


async def test_empty_decision_list_is_normal() -> None:
    assert await check_items([]) == []


async def test_enforce_maximum_three_even_if_model_ignores_schema() -> None:
    items = [
        item("Report budget changes", "Our costs doubled."),
        item("Report schedule changes", "Launch is tomorrow.", "call"),
        item("Report assignments", "Asha, take the new ticket."),
        item("Track reviews", "Review approved.", "summary"),
    ]
    assert await check_items(items) == [WakeDecision.model_validate(row) for row in items[:3]]
