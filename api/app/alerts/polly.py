"""Generate private, short-lived playback links for spoken alerts."""

import asyncio
import logging
from contextlib import closing
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import get_settings

logger = logging.getLogger(__name__)
AUDIO_ERRORS = (BotoCoreError, ClientError, OSError, ValueError, RuntimeError)


@lru_cache
def _client(service: str) -> Any:
    session = boto3.Session(region_name=get_settings().AWS_REGION)
    # Bound how long the alert page waits for audio. Only retry Polly via Raveena.
    config = Config(
        connect_timeout=3,
        read_timeout=5,
        retries={"total_max_attempts": 1 if service == "polly" else 2},
        signature_version="s3v4" if service == "s3" else "v4",
    )
    return session.client(service, config=config)


def _speech(text: str, engine: str, voice: str) -> bytes:
    response = _client("polly").synthesize_speech(
        Text=text, Engine=engine, VoiceId=voice, LanguageCode="en-IN", OutputFormat="mp3"
    )
    with closing(response["AudioStream"]) as stream:
        data = stream.read()
    if not data:
        raise ValueError("Polly returned no audio")
    return data


async def synthesize(text: str) -> bytes:
    try:
        return await asyncio.to_thread(_speech, text, "neural", get_settings().POLLY_VOICE_ID)
    except AUDIO_ERRORS as exc:
        logger.warning("Neural Polly failed (%s), trying standard Raveena", type(exc).__name__)
        return await asyncio.to_thread(_speech, text, "standard", "Raveena")


async def save_alert_audio(meeting_id: str, alert_id: str, text: str) -> str:
    bucket = get_settings().S3_BUCKET
    if not bucket:
        raise ValueError("S3_BUCKET is required for alert audio")
    key = f"alerts/{meeting_id}/{alert_id}.mp3"
    audio = await synthesize(text)
    s3 = await asyncio.to_thread(_client, "s3")
    await asyncio.to_thread(
        s3.put_object, Bucket=bucket, Key=key, Body=audio, ContentType="audio/mpeg"
    )
    return key


async def presigned_audio_url(key: str) -> str:
    s3 = await asyncio.to_thread(_client, "s3")
    return await asyncio.to_thread(
        s3.generate_presigned_url,
        "get_object",
        Params={"Bucket": get_settings().S3_BUCKET, "Key": key},
        ExpiresIn=3600,
    )
