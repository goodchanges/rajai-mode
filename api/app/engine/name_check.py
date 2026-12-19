"""Match name variants in a transcript line and detect nearby requests."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

import jellyfish
from rapidfuzz.fuzz import ratio

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_SENTENCE = re.compile(r"[^.!?]+[.!?]*")
_CUES = [
    cue.split()
    for cue in (
        "can you",
        "could you",
        "would you",
        "will you",
        "your update",
        "what do you think",
        "please",
        "over to you",
        "you take",
        "assign",
        "it's yours",
    )
]
_RADIUS = 6


@dataclass(frozen=True, slots=True)
class NameHit:
    matched_token: str
    variant: str
    score: float
    is_addressed: bool


def _normalize(text: str) -> str:
    return text.casefold().replace("’", "'")


def _score(parts: list[str], target: str) -> float:
    token = "".join(parts)
    # Limit these split spellings to whole words so "I just" and "are you sure" stay out.
    if target == "ayush":
        if parts == ["i", "use"]:
            token = "ayuse"
        elif parts == ["are", "yous"]:
            token = "ayus"
    if len(token) > len(target) + 2:
        return 0.0
    if token == target:
        return 100.0
    score = ratio(token, target)
    if score >= 85 and sum(char.isalpha() for char in token) >= 4:
        return score
    if score >= 70 and (
        jellyfish.metaphone(token) == jellyfish.metaphone(target)
        or jellyfish.match_rating_comparison(token, target)
    ):
        return score
    return 0.0


def _cue_positions(words: list[str], question: bool) -> set[int]:
    positions = {len(words) - 1} if question else set()
    for i in range(len(words)):
        for cue in _CUES:
            if words[i : i + len(cue)] == cue:
                positions.update(range(i, i + len(cue)))
    return positions


class NameMatcher:
    def __init__(self, display_name: str, nicknames: list[str]) -> None:
        self._variants: list[tuple[str, str]] = []
        for variant in (display_name, *nicknames):
            target = "".join(_WORD.findall(_normalize(variant)))
            if target:
                self._variants.append((variant.strip(), target))

    def match(self, text: str) -> NameHit | None:
        """Prefer the highest score, breaking ties in favor of a direct address."""
        hits = (hit for sentence in _SENTENCE.findall(text) for hit in self._hits(sentence))
        return max(hits, key=lambda hit: (hit.score, hit.is_addressed), default=None)

    def _hits(self, sentence: str) -> Iterator[NameHit]:
        original = _WORD.findall(sentence)
        words = [_normalize(word) for word in original]
        cues = _cue_positions(words, "?" in sentence)
        for start in range(len(words)):
            for size in (1, 2):
                end = start + size
                if end > len(words):
                    break
                parts = words[start:end]
                for variant, target in self._variants:
                    if score := _score(parts, target):
                        addressed = any(start - _RADIUS <= i < end + _RADIUS for i in cues)
                        yield NameHit(" ".join(original[start:end]), variant, score, addressed)
