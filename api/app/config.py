from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=API_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    AWS_REGION: str = "ap-southeast-2"
    STORE: Literal["memory", "dynamo"] = "memory"
    API_URL: str = ""
    API_KEY: str = Field(default="", repr=False)
    TABLE_MEETINGS: str = "rajai-meetings"
    TABLE_TRANSCRIPT: str = "rajai-transcript"
    TABLE_ALERTS: str = "rajai-alerts"
    TABLE_USERS: str = "rajai-users"
    S3_BUCKET: str = ""

    BEDROCK_FAST_MODEL_ID: str = "apac.amazon.nova-pro-v1:0"
    BEDROCK_SUMMARY_MODEL_ID: str = "apac.amazon.nova-pro-v1:0"
    WHISPER_MODEL: str = "small.en"
    WHISPER_COMPUTE_TYPE: str = "int8"
    POLLY_VOICE_ID: str = "Kajal"

    VAPID_PUBLIC_KEY: str = ""
    VAPID_PRIVATE_KEY: str = Field(default="", repr=False)
    VAPID_SUBJECT: str = ""
    WEB_BASE_URL: str = "http://localhost:3000"
    VEXA_API_URL: str = "http://127.0.0.1:18056"
    VEXA_API_KEY: str = Field(default="", repr=False)

    SCHEDULER_QUEUE_URL: str = ""
    SCHEDULER_QUEUE_ARN: str = ""
    SCHEDULER_ROLE_ARN: str = ""
    JOIN_EARLY_SECONDS: int = Field(default=60, ge=0)
    AI_CHECK_INTERVAL_S: int = Field(default=15, gt=0)
    CALL_COOLDOWN_S: int = Field(default=300, ge=0)
    RUN_SCHEDULER_POLLER: bool = False
    FIXTURES_DIR: Path = API_DIR.parent / "fixtures"

    @field_validator("FIXTURES_DIR")
    @classmethod
    def resolve_fixtures_dir(cls, path: Path) -> Path:
        return (API_DIR / path).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
