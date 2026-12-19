import json
from pathlib import Path

import pytest

from app.engine.name_check import NameHit, NameMatcher


@pytest.fixture
def matcher() -> NameMatcher:
    return NameMatcher("Ayush", ["Ayu"])


@pytest.mark.parametrize(
    "text, token, variant, score, addressed",
    [
        ("Ayush, can you give us your update?", "Ayush", "Ayush", 100, True),
        ("I spoke to ayush today.", "ayush", "Ayush", 100, False),
        ("Aayush, ready?", "Aayush", "Ayush", 90.91, True),
        ("Ayus joined.", "Ayus", "Ayush", 88.89, False),
        ("Ayesh has the file.", "Ayesh", "Ayush", 80, False),
        ("Aiush, please review.", "Aiush", "Ayush", 80, True),
        ("AYU, over to you.", "AYU", "Ayu", 100, True),
        ("Ay ush, can you help?", "Ay ush", "Ayush", 100, True),
        ("I use, please take this.", "I use", "Ayush", 80, True),
        ("Are yous, can you help?", "Are yous", "Ayush", 88.89, True),
        ("I spoke to are yous today.", "are yous", "Ayush", 88.89, False),
        ("Aayush called Ayush.", "Ayush", "Ayush", 100, False),
        ("Ayush left. Ayu, are you back?", "Ayu", "Ayu", 100, True),
    ],
)
def test_name_hits(
    matcher: NameMatcher, text: str, token: str, variant: str, score: float, addressed: bool
) -> None:
    hit = matcher.match(text)
    assert hit is not None
    assert (hit.matched_token, hit.variant) == (token, variant)
    assert hit.score == pytest.approx(score, abs=0.01)
    assert hit.is_addressed is addressed


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ... ?!",
        "Ayushman from design sent the mockups",
        "Ayushman, could you please send the link?",
        "I just spoke with the team.",
        "I used the keyboard yesterday.",
        "Are you sure?",
        "Are you still there?",
        (
            "An engineer just discussed the weather and the review team plans to release early "
            "next month after the final round of testing."
        ),
    ],
)
def test_no_hit(matcher: NameMatcher, text: str) -> None:
    assert matcher.match(text) is None


@pytest.mark.parametrize(
    "target, spoken, expected",
    [
        ("Alexander", "Alexanderman", False),  # Ratio >85 but three extra characters.
        ("Alexander", "Alexanderia", True),
        ("Mary", "Merry", False),  # Same Metaphone code, ratio below 70.
        ("O'Neil", "O'Nail", True),  # Metaphone agrees, match rating is unavailable.
        ("O'Neil", "O'Xeil", False),  # Ratio above 70 without phonetic support.
        ("Helen", "Ellen", True),  # Match rating agrees, Metaphone differs.
        ("Lei", "Li", True),  # A short token can qualify through phonetics at 80.
        ("Sam", "I use", False),
        ("Sam", "are yous", False),
    ],
)
def test_matching_thresholds(target: str, spoken: str, expected: bool) -> None:
    assert (NameMatcher(target, []).match(spoken) is not None) is expected


def test_apostrophes_inside_words_preserve_the_spoken_spelling() -> None:
    hit = NameMatcher("O'Neil", []).match("O’NEIL, it’s yours.")
    assert hit == NameHit("O’NEIL", "O'Neil", 100, True)


@pytest.mark.parametrize(
    "cue",
    [
        "CAN YOU",
        "Could you",
        "would you",
        "will you",
        "your update",
        "what do you think",
        "please",
        "over to you",
        "you take",
        "assign",
        "it's yours",
    ],
)
def test_every_cue_without_question_mark(matcher: NameMatcher, cue: str) -> None:
    assert matcher.match(f"Ayush, {cue}.") == NameHit("Ayush", "Ayush", 100, True)


@pytest.mark.parametrize(
    "text, addressed",
    [
        ("Ayush?", True),
        ("Ayush one two three four five six? Next item.", True),
        ("Ayush one two three four five six seven?", False),
        ("Ayush one two three four five please.", True),
        ("Ayush one two three four five six please.", False),
        ("Over to you one two three four five Ayush.", True),
        ("Over to you one two three four five six Ayush.", False),
        ("Ayush is here. Can you start?", False),
        ("Ready? Ayush is here.", False),
        ("Ayush is pleased with the assignment.", False),
    ],
)
def test_address_window(matcher: NameMatcher, text: str, addressed: bool) -> None:
    assert matcher.match(text) == NameHit("Ayush", "Ayush", 100, addressed)


def test_every_practice_line(matcher: NameMatcher) -> None:
    path = Path(__file__).resolve().parents[2] / "fixtures" / "practice.transcript.json"
    lines = json.loads(path.read_text(encoding="utf-8"))["lines"]
    results = [(line["text"], matcher.match(line["text"])) for line in lines]
    for negative in (
        "Ayushman from Design sent new mock-ups last night. They look clean.",
        (
            "Okay, let's start. We have a few things to cover today. "
            "Priya, can you share your first update?"
        ),
    ):
        assert (negative, None) in results
    addressed = NameHit("Ayush", "Ayush", 100, True)
    assert [(text, hit) for text, hit in results if hit] == [
        (
            "We will pick up this later. Ayush, can you give us some updates about your login page?",
            addressed,
        ),
        ("Ayush, please take the payment bug. It's yours for this print.", addressed),
    ]
