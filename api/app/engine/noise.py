"""Suppress repeated alerts using timestamps on the meeting clock."""

from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz.fuzz import partial_ratio

from app.models import Alert, WakeDecision


@dataclass(frozen=True)
class NoiseGate:
    call_cooldown_s: float

    def admit(
        self, decision: WakeDecision, now_s: float, recent_alerts: Iterable[Alert]
    ) -> WakeDecision | None:
        if not decision.wake:
            return None
        if decision.level == "summary":
            return decision

        cooling_down = False
        for alert in recent_alerts:
            age_s = now_s - alert.at_s
            if age_s < 0:
                continue
            if age_s < 90 and decision.rule and decision.rule == alert.rule:
                return None
            if (
                age_s < 120
                and decision.quote
                and alert.quote
                and partial_ratio(decision.quote, alert.quote) >= 90
            ):
                return None
            if alert.level == "call" and age_s < self.call_cooldown_s:
                cooling_down = True

        if decision.level == "call" and cooling_down:
            return decision.model_copy(update={"level": "notify"})
        return decision
