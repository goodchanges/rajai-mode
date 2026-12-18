import pytest

from app.bedrock import Usage
from app.models import Alert, Level, TranscriptLine
from scripts.eval_wake import Moment, print_summary, score_alerts


def moment(
    name: str, end_s: float, phrase: str, level: Level | None = "call", text: str | None = None
) -> Moment:
    line = TranscriptLine(
        meeting_id="m", seq=0, start_s=end_s - 5, end_s=end_s, text=text or phrase
    )
    return Moment(id=name, phrase=phrase, level=level, line=line)


def alert(at_s: float, quote: str, level: Level = "notify") -> Alert:
    return Alert(
        meeting_id="m", at_s=at_s, level=level, quote=quote, rule="Test rule", reason="Matched"
    )


@pytest.mark.parametrize(
    "at_s, method",
    [(70.40, "extra"), (70.41, "quote"), (115.41, "quote"), (115.42, "extra")],
)
def test_window_includes_line_end_and_next_45_seconds(at_s: float, method: str) -> None:
    budget = moment("budget", 70.41, "The budget is capped.")
    [result] = score_alerts([budget], [alert(at_s, budget.phrase)])
    assert result.method == method
    assert result.moment == (budget if method == "quote" else None)


def test_later_fuzzy_quote_gets_priority_over_earlier_time_only_alert() -> None:
    deadline = moment("deadline", 123.79, "moving to the launch from 30th to 23rd")
    task = moment("task", 141.79, "Ayush, please take the payment bug", "notify")
    early = alert(142, "Testing starts on Monday.")
    later = alert(144, "moving the launch from 30th to 23rd")
    results = score_alerts([deadline, task], [later, early])
    assert [(r.alert, r.moment, r.method) for r in results] == [
        (early, task, "time"),
        (later, deadline, "quote"),
    ]
    assert later.level != deadline.level  # A downgrade still counts as a catch.


def test_single_alert_in_overlapping_windows_only_catches_quoted_moment() -> None:
    deadline = moment("deadline", 123.79, "The launch date changed.")
    task = moment("task", 141.79, "Ayush, please take the payment bug", "notify")
    [result] = score_alerts([deadline, task], [alert(141.79, task.phrase)])
    assert (result.moment, result.method) == (task, "quote")


def test_time_matches_earliest_uncaught_moment_once_then_leaves_extra() -> None:
    first = moment("first", 10, "The launch date changed.")
    second = moment("second", 30, "The budget is capped.")
    alerts = [alert(t, "Testing starts on Monday.") for t in (33, 31, 32)]
    results = score_alerts([second, first], alerts)
    assert [(r.alert.at_s, r.moment, r.method) for r in results] == [
        (31, first, "time"),
        (32, second, "time"),
        (33, None, "extra"),
    ]


@pytest.mark.parametrize("quote, method", [("abxde", "quote"), ("axcye", "time")])
def test_quote_matching_uses_inclusive_80_threshold(quote: str, method: str) -> None:
    [result] = score_alerts([moment("code", 10, "abcde")], [alert(10, quote)])
    assert result.method == method


def test_false_alarm_matches_full_negative_line_even_outside_wake_window() -> None:
    negative = moment(
        "other_update",
        31,
        "Priya, can you share your first update",
        level=None,
        text="We have a few things to cover today. Priya, can you share your first update?",
    )
    [result] = score_alerts([negative], [alert(120, "We have a few things to cover today.")])
    assert (result.moment, result.method) == (negative, "false alarm")


def test_summary_never_catches_a_wake_moment() -> None:
    deadline = moment("deadline", 20, "The launch date changed.")
    [result] = score_alerts([deadline], [alert(20, deadline.phrase, "summary")])
    assert (result.moment, result.method) == (None, "extra")


def test_false_alarm_fails_a_complete_run_but_extras_and_level_mismatches_do_not() -> None:
    positive = moment("task", 70, "Please fix the bug.")
    negative = moment("other", 30, "Priya, any news?", level=None)
    alerts = [alert(70, positive.phrase, "notify"), alert(150, "Goodbye everyone.")]
    rows = score_alerts([positive, negative], alerts)
    assert print_summary("Run", rows, 1, Usage(), "test")

    rows = score_alerts([positive, negative], [*alerts, alert(30, negative.phrase)])
    assert not print_summary("Run", rows, 1, Usage(), "test")
