from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app import bedrock, summary
from app.config import Settings
from app.models import Alert, Meeting, TranscriptLine
from app.store.memory import MemoryStore

NOTES = {
    "tldr": "The launch moved from 30th to 23rd.",
    "decisions": ["Launch earlier."],
    "tasks_for_you": [{"task": "Fix the payment bug.", "due": None}],
    "questions_for_you": [{"question": "Any login page update?", "asked_by": "Lead"}],
    "deadlines": [{"what": "Launch", "when": "23rd"}],
    "highlights": ["Phase 2 is capped at 8 lakh."],
}


@pytest.fixture
def converse(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    fake = AsyncMock(return_value=NOTES)
    monkeypatch.setattr(bedrock, "converse_tool", fake)
    settings = Settings(_env_file=None, BEDROCK_SUMMARY_MODEL_ID="test-summary")
    monkeypatch.setattr(summary, "get_settings", lambda: settings)
    return fake


def line(seq: int, text: str) -> TranscriptLine:
    return TranscriptLine(
        meeting_id="m", seq=seq, speaker="Lead", text=text, start_s=seq, end_s=seq + 1
    )


async def test_summary_shape_context_and_alerts(converse: AsyncMock) -> None:
    meeting = Meeting(meeting_id="m", display_name="Ayush", nicknames=["Ayu"], passcode="secret")
    lines = [
        line(61, "Ayu, any login page update?"),
        line(64, "Ayush, fix the payment bug."),
        line(65, "Launch moved from 30th to 23rd."),
        line(66, "Phase 2 is capped at 8 lakh."),
    ]
    alert = Alert(
        meeting_id="m",
        level="notify",
        at_s=65,
        quote=lines[1].text,
        reason="Private reasoning",
        rule="New task",
    )
    result = await summary.summarize(meeting, lines, [alert])
    assert result.model_dump() == NOTES
    converse.assert_awaited_once()
    model, system, messages, tool = converse.await_args.args
    assert model == "test-summary"
    assert "Ayush" in system and "Ayu" in system
    assert "Copy dates exactly as said" in system and "empty lists" in system
    assert set(tool["inputSchema"]["json"]["required"]) == set(NOTES)
    prompt = messages[0]["content"][0]["text"]
    assert "[01:01] Lead: Ayu, any login page update?" in prompt
    assert '"level": "notify"' in prompt and '"quote": "Ayush, fix the payment bug."' in prompt
    assert meeting.passcode not in system + prompt and alert.reason not in prompt


async def test_empty_summary_skips_bedrock(converse: AsyncMock) -> None:
    result = await summary.summarize(Meeting(meeting_id="m", display_name="Sam"), [], [])
    assert result.tldr == "Nothing was said while the notetaker was in the meeting."
    assert all(value == [] for value in result.model_dump(exclude={"tldr"}).values())
    converse.assert_not_awaited()


async def test_long_transcript_splits_and_merges_in_order(converse: AsyncMock) -> None:
    meeting = Meeting(meeting_id="m", display_name="Sam")
    converse.side_effect = [
        dict(NOTES, tldr="First recap."),
        dict(NOTES, tldr="Later correction."),
        NOTES,
    ]
    lines = [line(0, "start " * 40_000 + "finish")]
    assert (await summary.summarize(meeting, lines, [])).model_dump() == NOTES
    first, second, merge = [
        call.args[2][0]["content"][0]["text"] for call in converse.await_args_list
    ]
    assert first.count("start") == 40_000 and "finish" not in first
    assert "finish" in second and "start" not in second
    assert merge.index("First recap.") < merge.index("Later correction.")
    assert "start start" not in merge


async def test_saved_summary_reads_every_transcript_page(converse: AsyncMock) -> None:
    store = MemoryStore()
    meeting = Meeting(meeting_id="m", display_name="Sam")
    await store.append_transcript_lines([line(i, f"Line {i}.") for i in range(501)])
    assert await summary.summarize_saved(meeting, store) == NOTES
    prompt = converse.await_args.args[2][0]["content"][0]["text"]
    assert prompt.count("Lead: Line ") == 501
    assert prompt.index("Line 0.") < prompt.index("Line 500.")


async def test_answered_question_and_unknown_fields(converse: AsyncMock) -> None:
    lines = [line(0, "Sam, can you update us?"), line(1, "Almost done.")]
    converse.return_value = dict(
        NOTES,
        tasks_for_you=[{"task": "Send the link.", "due": "null"}],
        questions_for_you=[{"question": lines[0].text, "asked_by": "null"}],
    )
    result = await summary.summarize(Meeting(meeting_id="m", display_name="Sam"), lines, [])
    assert result.tasks_for_you[0].due is None
    assert result.questions_for_you[0].asked_by is None
    assert result.questions_for_you[0].question == lines[0].text
    tool = converse.await_args.args[3]["inputSchema"]["json"]
    questions = tool["properties"]["questions_for_you"]
    assert "answered update requests" in questions["description"]
    assert questions["items"]["required"] == ["question", "asked_by"]


def test_summary_validates_nested_fields_and_limits_tldr() -> None:
    result = summary.Summary.model_validate(dict(NOTES, tldr="One. Two? Three! Four."))
    assert result.tldr == "One. Two? Three!"
    with pytest.raises(ValidationError):
        summary.Summary.model_validate(dict(NOTES, tasks_for_you=[{"task": "Missing due"}]))
