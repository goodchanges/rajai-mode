import pytest

from app.engine.noise import NoiseGate
from app.models import Alert, Level, WakeDecision


def alert(
    at_s: float,
    level: Level = "notify",
    rule: str = "Budget changes",
    quote: str = "The budget is capped at eight lakh.",
) -> Alert:
    return Alert(
        meeting_id="demo", level=level, rule=rule, reason="Matched", quote=quote, at_s=at_s
    )


@pytest.mark.parametrize("level", [None, "summary", "notify", "call"])
def test_no_wake_always_suppressed(level: Level | None) -> None:
    assert NoiseGate(300).admit(WakeDecision(wake=False, level=level), 10, []) is None


def test_summary_bypasses_duplicate_checks() -> None:
    prior = alert(10, "call")
    highlight = WakeDecision(wake=True, level="summary", rule=prior.rule, quote=prior.quote)
    assert NoiseGate(300).admit(highlight, 11, [prior]) == highlight


@pytest.mark.parametrize(
    ("cooldown", "age", "prior_level", "expected"),
    [
        (300, 0, "call", "notify"),
        (300, 299.99, "call", "notify"),
        (300, 300, "call", "call"),
        (300, 301, "call", "call"),
        (300, 5, "notify", "call"),
        (0, 0, "call", "call"),
        (12.5, 12, "call", "notify"),
        (12.5, 12.5, "call", "call"),
    ],
)
def test_call_cooldown(cooldown: float, age: float, prior_level: Level, expected: Level) -> None:
    decision = WakeDecision(
        wake=True, level="call", rule="New assignment", reason="Assigned", quote="Take this bug."
    )
    original = decision.model_copy()
    result = NoiseGate(cooldown).admit(decision, 400, [alert(400 - age, prior_level)])
    assert decision == original
    assert result == original.model_copy(update={"level": expected})


@pytest.mark.parametrize(
    ("age", "same_rule", "suppressed"),
    [
        (0, True, True),
        (89.99, True, True),
        (90, True, False),
        (90, False, True),
        (119.99, False, True),
        (120, False, False),
        (-1, True, False),
        (-1, False, False),
    ],
)
def test_suppression_windows(age: float, same_rule: bool, suppressed: bool) -> None:
    prior = alert(200 - age, "call")
    decision = WakeDecision(
        wake=True,
        level="notify",
        rule=prior.rule if same_rule else "Client updates",
        quote="We cut spending." if same_rule else prior.quote,
    )
    result = NoiseGate(300).admit(decision, 200, [prior])
    assert result == (None if suppressed else decision)


@pytest.mark.parametrize(
    ("quote", "previous", "duplicate"),
    [
        ("Take the payment bug", "Ayush, please take the payment bug today.", True),
        ("Take the payment bug", "Take the payments bug", True),
        ("abcdefghij", "abcdXfghij", True),  # Exactly 90
        ("abcdefghij", "abcdXYghij", False),
        ("Update the login page", "QA starts on Monday", False),
        (None, "QA starts on Monday", False),
        ("", "", False),
    ],
)
def test_quote_similarity(quote: str | None, previous: str, duplicate: bool) -> None:
    decision = WakeDecision(wake=True, level="call", quote=quote)
    result = NoiseGate(300).admit(decision, 60, [alert(10, quote=previous)])
    assert result == (None if duplicate else decision)


def test_unsorted_history_and_duplicate_after_cooldown_match() -> None:
    gate = NoiseGate(300)
    decision = WakeDecision(wake=True, level="call", rule="New assignment", quote="Take this bug.")
    history = [alert(250, "call"), alert(0), alert(390)]
    result = gate.admit(decision, 400, iter(history))
    assert result is not None and result.level == "notify"
    history.append(alert(350, quote="Take this bug."))
    assert gate.admit(decision, 400, iter(history)) is None
    assert gate.admit(decision, 400, []) == decision
