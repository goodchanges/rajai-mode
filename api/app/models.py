from datetime import UTC, datetime
from secrets import token_hex
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, computed_field, field_validator

Level = Literal["call", "notify", "summary"]
MeetingStatus = Literal["scheduled", "joining", "live", "ended", "failed", "cancelled"]
SourceKind = Literal["live", "replay_transcript", "replay_audio"]


def utc_now() -> datetime:
    return datetime.now(UTC)


def build_bot_name(display_name: str) -> str:
    allowed = "".join(
        char for char in display_name if char.isalpha() or char.isdigit() or char in " -'_@."
    )
    clean_name = " ".join(allowed.split()) or "Someone"
    return f"{clean_name} - AI notetaker"


class TranscriptLine(BaseModel):
    meeting_id: str
    seq: int = Field(ge=0)
    speaker: str = "Speaker 1"
    text: str
    start_s: float = Field(ge=0)
    end_s: float = Field(ge=0)
    segment_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class Rule(BaseModel):
    id: str
    text: str
    level: Level


class WakeDecision(BaseModel):
    wake: bool
    level: Level | None = None
    rule: str | None = None
    reason: str | None = None
    quote: str | None = None


class Meeting(BaseModel):
    meeting_id: str
    user_id: str = "demo"
    meeting_url: str | None = None
    passcode: str | None = Field(default=None, repr=False)
    platform: str | None = None
    native_meeting_id: str | None = None
    display_name: str = Field(min_length=1, max_length=40)
    nicknames: list[str] = Field(default_factory=list)
    rules: list[Rule] = Field(default_factory=list)
    auto_mode: bool = Field(default_factory=lambda data: not data["rules"])
    start_at: AwareDatetime | None = None
    status: MeetingStatus = "scheduled"
    status_since: AwareDatetime | None = Field(default=None, exclude_if=lambda value: value is None)
    vexa_status: str | None = None
    t0: float | None = Field(default=None, allow_inf_nan=False)
    error: str | None = None
    source_kind: SourceKind = "live"
    replay_name: str | None = None
    selfie_key: str | None = None
    schedule_name: str | None = None
    summary: dict[str, JsonValue] | None = None
    summary_error: str | None = None
    created_at: AwareDatetime = Field(default_factory=utc_now)
    joined_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None

    @computed_field
    @property
    def bot_name(self) -> str:
        return build_bot_name(self.display_name)

    @field_validator("start_at")
    @classmethod
    def start_in_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


def new_alert_id() -> str:
    timestamp = utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return f"{timestamp}-{token_hex(2)}"


class Alert(BaseModel):
    meeting_id: str
    alert_id: str = Field(default_factory=new_alert_id)
    level: Level
    rule: str
    reason: str
    quote: str
    at_s: float = Field(ge=0)
    created_at: AwareDatetime = Field(default_factory=utc_now)
    audio_key: str | None = None
    delivery_results: dict[str, JsonValue] = Field(default_factory=dict)
    feedback: Literal["up", "down"] | None = None


class User(BaseModel):
    user_id: str = "demo"
    push_subscriptions: list[dict[str, JsonValue]] = Field(default_factory=list)
    recent_thumbs_down: list[dict[str, str]] = Field(default_factory=list)

    @field_validator("recent_thumbs_down")
    @classmethod
    def keep_latest_feedback(cls, entries: list[dict[str, str]]) -> list[dict[str, str]]:
        return entries[-20:]
