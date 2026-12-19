"""Replay a local fixture through the real wake engine and score its stored alerts."""

import argparse
import asyncio
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal
from uuid import uuid4

from rapidfuzz.fuzz import partial_ratio

from app.bedrock import Usage, track_usage
from app.config import Settings, get_settings
from app.engine.ai_check import AiChecker
from app.engine.runner import LoggingDispatcher, MeetingRunner
from app.models import Alert, Meeting, Rule, TranscriptLine
from app.schemas import MeetingInput
from app.sources.transcript_file import TranscriptFileSource
from app.store.memory import MemoryStore
from scripts.eval_trace import EvalTrace, GateEvent

# Approximate Sydney USD per million input/output tokens. Check the Bedrock pricing
# page before relying on these estimates: https://aws.amazon.com/bedrock/pricing/
USD_PER_MILLION = {"nova-lite": (0.063, 0.252), "nova-pro": (0.84, 3.36)}
MATCH_THRESHOLD = 80
WINDOW_S = 45
AUTO_REQUIRED = {"update", "deadline", "task"}


@dataclass(frozen=True)
class Moment:
    id: str
    phrase: str
    level: str | None
    line: TranscriptLine


@dataclass(frozen=True)
class Assignment:
    alert: Alert
    moment: Moment | None
    method: Literal["quote", "time", "false alarm", "extra"]
    gate: GateEvent | None = None

    @property
    def model_level(self) -> str:
        return self.gate.model_level if self.gate else self.alert.level


def similarity(first: str, second: str) -> float:
    a, b = (" ".join(text.casefold().split()) for text in (first, second))
    return partial_ratio(a, b) if a and b else 0.0


def load_moments(transcript: Path, expected: Path) -> list[Moment]:
    """Resolve every phrase before spending tokens. Prefer the annotated time on ties."""
    lines = [
        TranscriptLine(meeting_id="fixture", seq=i, **line)
        for i, line in enumerate(json.loads(transcript.read_text(encoding="utf-8"))["lines"])
    ]
    targets = json.loads(expected.read_text(encoding="utf-8"))
    moments: list[Moment] = []
    missing: list[str] = []
    for group in ("must_wake", "must_not_wake"):
        for item in targets[group]:
            phrase = item["phrase"]
            start = item.get("start_s", 0)
            best = max(
                lines,
                key=lambda line: (similarity(phrase, line.text), -abs(line.start_s - start)),
                default=None,
            )
            if best is None or similarity(phrase, best.text) < MATCH_THRESHOLD:
                missing.append(f"{item['id']} ({phrase})")
                continue
            level = item["level"] if group == "must_wake" else None
            moments.append(Moment(item["id"], phrase, level, best))
    if missing:
        raise ValueError("Transcript missing expected phrases: " + ", ".join(missing))
    if not targets["must_wake"] or len({m.id for m in moments}) != len(moments):
        raise ValueError("Expected moments need unique IDs and at least one must_wake")
    return sorted(moments, key=lambda m: m.line.end_s)


def score_alerts(moments: list[Moment], alerts: list[Alert]) -> list[Assignment]:
    ordered = sorted(alerts, key=lambda a: a.at_s)
    uncaught = sorted((m for m in moments if m.level is not None), key=lambda m: m.line.end_s)
    negatives = [m for m in moments if m.level is None]
    assigned: dict[int, Assignment] = {}

    # Complete the quote pass before any time-only match can claim a moment.
    for method in ("quote", "time"):
        for i, alert in enumerate(ordered):
            if i in assigned or alert.level not in ("call", "notify"):
                continue
            candidates = [
                m for m in uncaught if m.line.end_s <= alert.at_s <= m.line.end_s + WINDOW_S
            ]
            if not candidates:
                continue
            if method == "quote":
                match = max(candidates, key=lambda m: similarity(alert.quote, m.phrase))
                if similarity(alert.quote, match.phrase) < MATCH_THRESHOLD:
                    continue
            else:
                match = candidates[0]
            assigned[i] = Assignment(alert, match, method)
            uncaught.remove(match)

    for i, alert in enumerate(ordered):
        if i in assigned:
            continue
        match = max(negatives, key=lambda m: similarity(alert.quote, m.line.text), default=None)
        if match and similarity(alert.quote, match.line.text) >= MATCH_THRESHOLD:
            assigned[i] = Assignment(alert, match, "false alarm")
        else:
            assigned[i] = Assignment(alert, None, "extra")
    return [assigned[i] for i in range(len(ordered))]


async def run_once(
    settings: Settings, config: MeetingInput, path: Path, auto: bool
) -> tuple[list[Alert], Usage, EvalTrace]:
    store = MemoryStore()
    rules = (
        []
        if auto
        else [
            Rule(id=str(i), text=rule.text, level=rule.level) for i, rule in enumerate(config.rules)
        ]
    )
    meeting = await store.create_meeting(
        Meeting(meeting_id=uuid4().hex, rules=rules, **config.model_dump(exclude={"rules"}))
    )
    source = TranscriptFileSource(meeting.meeting_id, path, speed=0)
    trace = EvalTrace()
    runner = MeetingRunner(
        meeting,
        source,
        store,
        AiChecker(settings=settings, on_check=trace.on_check),
        LoggingDispatcher(),
        settings,
        on_gate=trace.on_gate,
        summary_hook=None,  # Only wake checks belong in this evaluation's usage totals.
    )
    with track_usage() as usage:
        await runner.run()
    finished = await store.get_meeting(meeting.meeting_id)
    if finished is None or finished.status != "ended":
        reason = finished.error if finished else "meeting missing"
        raise RuntimeError(f"Replay failed after {usage.calls} calls: {reason}")
    # A meeting can finish with missing decisions. Scoring those as misses would bias the eval.
    if runner.skipped_checks:
        unit = "check" if runner.skipped_checks == 1 else "checks"
        raise RuntimeError(
            f"Incomplete evaluation. Runner skipped {runner.skipped_checks} AI {unit}."
        )
    alerts = {a.alert_id: a for a in await store.list_alerts(meeting.meeting_id)}
    if alerts.keys() != trace.admitted.keys():
        raise RuntimeError("Stored alerts and gate decisions disagree")
    # Several alerts can have the same at_s. Keep the decision order for tied times.
    return [alerts[key] for key in trace.admitted], usage, trace


def print_table(moments: list[Moment], assignments: list[Assignment]) -> None:
    print(
        f"{'Moment':<16} {'End s':>7} {'At s':>7}  {'Expected':<8} {'AI':<8} {'Stored':<8} Result"
    )
    seen = set()
    for row in assignments:
        alert, moment = row.alert, row.moment
        name = moment.id if moment else "-"
        end = f"{moment.line.end_s:.2f}" if moment else "-"
        level = moment.level if moment and moment.level else "-"
        result = row.method.upper()
        if row.method in ("quote", "time"):
            result = f"CAUGHT by {row.method}"
            if level != row.model_level:
                result += " (level mismatch)"
        if row.gate and row.model_level != row.gate.decision.level:
            result += f" (rule enforced {row.gate.decision.level})"
        if row.gate and row.gate.downgraded:
            result += " (downgraded by cooldown)"
        seen.add(name)
        print(
            f"{name:<16} {end:>7} {alert.at_s:7.2f}  {level:<8} {row.model_level:<8} {alert.level:<8} "
            f"{result} | {' '.join(alert.quote.split())}"
        )
    for moment in moments:
        if moment.id not in seen:
            status = "MISSED" if moment.level else "CLEAR"
            print(
                f"{moment.id:<16} {moment.line.end_s:7.2f} {'-':>7}  "
                f"{moment.level or '-':<8} {'-':<8} {'-':<8} {status}"
            )


def print_summary(
    title: str,
    rows: list[Assignment],
    expected: int,
    usage: Usage,
    model: str,
    *,
    runs: int = 1,
    checks: int = 0,
) -> bool:
    caught = [r for r in rows if r.method in ("quote", "time")]
    correct = sum(r.moment is not None and r.model_level == r.moment.level for r in caught)
    downgraded = sum(r.gate is not None and r.gate.downgraded for r in rows)
    false_alarms = sum(r.method == "false alarm" for r in rows)
    extras = sum(r.method == "extra" for r in rows)
    rates = next((rates for family, rates in USD_PER_MILLION.items() if family in model), None)
    cost = "unpriced (add model rates to USD_PER_MILLION)"
    if rates:
        usd = (usage.input_tokens * rates[0] + usage.output_tokens * rates[1]) / 1_000_000
        cost = f"${usd:.6f} USD"
        if checks:
            cost += f", ${usd / runs:.6f}/run, ${usd * 240 / checks:.6f}/hour at 240 checks/hour"
    print(
        f"{title}: caught {len(caught)}/{expected}, level correct {correct}/{expected}, "
        f"false alarms {false_alarms}, extras {extras}\n"
        f"Level scored pre-gate, downgraded by cooldown {downgraded}, checks {checks}\n"
        f"Bedrock calls {usage.calls}, input tokens {usage.input_tokens}, "
        f"output tokens {usage.output_tokens}, estimated cost {cost}",
        flush=True,
    )
    return len(caught) == expected and not false_alarms


async def evaluate(name: str, auto: bool, runs: int, model: str | None) -> int:
    settings = get_settings()
    if model:
        settings = settings.model_copy(update={"BEDROCK_FAST_MODEL_ID": model})
    model_id = settings.BEDROCK_FAST_MODEL_ID
    root = settings.FIXTURES_DIR
    path = root / f"{name}.transcript.json"
    moments = load_moments(path, root / f"{name}.expected.json")
    data = json.loads((root / f"{name}.config.json").read_text(encoding="utf-8"))
    config = MeetingInput.model_validate(
        {**data, "source_kind": "replay_transcript", "replay_name": name}
    )
    expected = sum(m.level is not None for m in moments)
    all_rows: list[Assignment] = []
    total = Usage()
    checks = 0
    passed = True
    print(f"{name} | {'auto' if auto else 'custom'} | {model_id} | {settings.AWS_REGION}")
    for run in range(1, runs + 1):
        print(f"\nRun {run}/{runs}", flush=True)
        alerts, usage, trace = await run_once(settings, config, path, auto)
        rows = [
            replace(row, gate=trace.admitted[row.alert.alert_id])
            for row in score_alerts(moments, alerts)
        ]
        print_table(moments, rows)
        caught = {r.moment.id for r in rows if r.moment and r.method in ("quote", "time")}
        for moment in moments:
            if moment.level and moment.id not in caught:
                trace.print_miss(moment.id, moment.line.seq)
        checks += len(trace.checks)
        complete = print_summary(
            f"Run {run}", rows, expected, usage, model_id, checks=len(trace.checks)
        )
        if auto and name == "practice":
            complete = AUTO_REQUIRED <= caught
        passed = passed and complete
        all_rows.extend(rows)
        total.calls += usage.calls
        total.input_tokens += usage.input_tokens
        total.output_tokens += usage.output_tokens

    print_summary("\nTotal", all_rows, expected * runs, total, model_id, runs=runs, checks=checks)
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Base name of the transcript, config and expected fixtures")
    parser.add_argument("--auto", action="store_true", help="Ignore custom rules")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--model", help="Override the fast Bedrock model for this evaluation")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    if not re.fullmatch(r"[\w.-]+", args.name, re.ASCII) or args.name in {".", ".."}:
        parser.error("Invalid fixture name")
    try:
        return asyncio.run(evaluate(args.name, args.auto, args.runs, args.model))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Evaluation stopped: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
