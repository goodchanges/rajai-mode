import re
from datetime import datetime, timedelta
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, AwareDatetime, BaseModel, Field, field_validator, model_validator

from app.models import Alert, Level, Meeting, utc_now


def https_host(value: str) -> str:
    url = AnyHttpUrl(value)
    raw = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.host
        or raw.hostname != url.host
        or raw.username is not None
        or "\\" in value
        or any(char.isspace() for char in value)
    ):
        raise ValueError("Use an HTTPS URL with an unambiguous host")
    return url.host


class RuleInput(BaseModel):
    text: str = Field(min_length=3, max_length=300)
    level: Level

    @field_validator("text")
    @classmethod
    def meaningful_text(cls, text: str) -> str:
        if len(text.strip()) < 3:
            raise ValueError("Rule text must have at least three characters")
        return text


class SelfieInput(BaseModel):
    content_type: Literal["image/jpeg", "image/png", "image/webp"]


class SelfieUpload(BaseModel):
    url: str
    fields: dict[str, str]
    key: str


def valid_selfie_key(key: str) -> bool:
    return re.fullmatch(r"selfies/demo/[A-Za-z0-9][A-Za-z0-9_.-]*", key) is not None


class MeetingInput(BaseModel):
    meeting_url: str | None = None
    passcode: str | None = Field(default=None, repr=False)
    display_name: str = Field(min_length=1, max_length=40)
    nicknames: list[str] = Field(default_factory=list)
    rules: list[RuleInput] = Field(default_factory=list, max_length=10)
    start_at: AwareDatetime | None = None
    source_kind: Literal["live", "replay_transcript"] = "live"
    replay_name: str | None = None
    selfie_key: str | None = Field(default=None, max_length=1024)

    @field_validator("selfie_key")
    @classmethod
    def check_selfie_key(cls, key: str | None) -> str | None:
        if key is not None and not valid_selfie_key(key):
            raise ValueError("Use a photo uploaded for this user")
        return key

    @field_validator("display_name")
    @classmethod
    def nonblank_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Display name cannot be blank")
        return name.strip()

    @field_validator("start_at", mode="before")
    @classmethod
    def parse_start_time(cls, value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Use an ISO 8601 date and time with an offset")
        return datetime.fromisoformat(value)

    @model_validator(mode="after")
    def validate_meeting(self) -> Self:
        if self.start_at is not None and self.start_at < utc_now() - timedelta(minutes=5):
            raise ValueError("Start time is more than five minutes in the past")
        if self.source_kind == "live":
            if not self.meeting_url:
                raise ValueError("A live meeting needs an HTTPS meeting URL")
            host = https_host(self.meeting_url)
            allowed_hosts = {
                "meet.google.com",
                "zoom.us",
                "teams.microsoft.com",
                "teams.live.com",
                "teams.cloud.microsoft",
            }
            zoom_subdomain = re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+zoom\.us", host
            )
            if host not in allowed_hosts and not zoom_subdomain:
                raise ValueError("Use a Google Meet, Zoom or Teams meeting URL")
        return self


class MeetingDetail(Meeting):
    selfie_url: str | None = Field(default=None, exclude_if=lambda value: value is None)


class DashboardMeeting(MeetingDetail):
    alert_count: int


class AlertDetail(Alert):
    meeting_url: str | None
    display_name: str
    audio_url: str | None
    selfie_url: str | None = Field(default=None, exclude_if=lambda value: value is None)


class FeedbackInput(BaseModel):
    verdict: Literal["up", "down"]


class PushEndpoint(BaseModel):
    endpoint: str

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        https_host(value)
        return value


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1)
    auth: str = Field(min_length=1)


class PushSubscription(PushEndpoint):
    keys: PushKeys
    expiration_time: int | float | None = Field(default=None, alias="expirationTime")
