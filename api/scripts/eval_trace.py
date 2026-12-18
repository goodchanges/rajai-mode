"""Keep replay-only diagnostics out of persisted alerts and server logs."""

import json
from dataclasses import dataclass, field
from typing import Any

from app.engine.ai_check import CheckTrace
from app.models import Alert, WakeDecision


@dataclass(frozen=True)
class GateEvent:
    model_level: str
    decision: WakeDecision
    alert: Alert | None

    @property
    def downgraded(self) -> bool:
        return (
            self.decision.level == "call"
            and self.alert is not None
            and self.alert.level == "notify"
        )

    def describe(self) -> str:
        if self.alert is None:
            return f"suppressed {self.decision.level}"
        if self.downgraded:
            return "call -> notify (downgraded by cooldown)"
        return f"admitted {self.alert.level}"


@dataclass
class RecordedCheck:
    trace: CheckTrace
    events: dict[int, GateEvent] = field(default_factory=dict)

    def explain(self) -> str:
        if not self.trace.raw["decisions"]:
            return "The model returned an empty list."
        reasons = []
        for i in range(len(self.trace.raw["decisions"])):
            if i in self.trace.rejected:
                reasons.append(f"validation skipped item {i + 1} ({self.trace.rejected[i]})")
            else:
                event = self.events[i]
                if event.alert is None:
                    reasons.append(f"NoiseGate suppressed item {i + 1}")
                elif event.alert.level == "summary":
                    reasons.append(f"item {i + 1} was a summary highlight")
                else:
                    reasons.append(f"item {i + 1} was assigned to another moment")
        return ", ".join(reasons) + "."

    def print_miss(self, name: str) -> None:
        print(f"MISS {name} at check {self.trace.at_s:.2f}s | {self.explain()}")
        print("Transcript window")
        print(self.trace.transcript)
        print("Raw tool output")
        print(json.dumps(self.trace.raw, ensure_ascii=False))
        if not self.events:
            print("NoiseGate received no decisions.")
        for i, event in self.events.items():
            print(f"NoiseGate item {i + 1} | {event.describe()}")


@dataclass
class EvalTrace:
    checks: list[RecordedCheck] = field(default_factory=list)
    admitted: dict[str, GateEvent] = field(default_factory=dict)

    def on_check(self, trace: CheckTrace) -> None:
        self.checks.append(RecordedCheck(trace))

    def on_gate(self, decision: WakeDecision, alert: Alert | None) -> None:
        # The runner evaluates a complete window in order before reading another line.
        check = self.checks[-1]
        items: list[dict[str, Any]] = check.trace.raw["decisions"]
        i = next(
            i for i in range(len(items)) if i not in check.trace.rejected and i not in check.events
        )
        event = GateEvent(items[i]["level"], decision, alert)
        check.events[i] = event
        if alert is not None:
            self.admitted[alert.alert_id] = event

    def print_miss(self, name: str, seq: int) -> None:
        for check in self.checks:
            if seq in check.trace.new_seqs:
                check.print_miss(name)
                return
        print(f"MISS {name} | No check included this line as new speech. No tool or gate output.")
