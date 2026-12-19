"""Sign private image transfers against the configured regional media bucket."""

import asyncio
import logging
from functools import lru_cache
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import Settings
from app.schemas import SelfieInput, SelfieUpload, valid_selfie_key

logger = logging.getLogger(__name__)
MAX_BYTES = 5 * 1024 * 1024
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
SIGNING_ERRORS = (BotoCoreError, ClientError, OSError, ValueError, RuntimeError)


@lru_cache(maxsize=1)
def _s3(region: str) -> Any:
    # A regional POST endpoint avoids redirects during browser uploads.
    return boto3.Session(region_name=region).client(
        "s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
    )


def create_upload(settings: Settings, body: SelfieInput) -> SelfieUpload:
    if not settings.S3_BUCKET:
        raise ValueError("Missing media bucket")
    key = f"selfies/demo/{uuid4()}.{EXTENSIONS[body.content_type]}"
    # Boto3 adds the bucket and key conditions, but not the Content-Type restriction.
    post = _s3(settings.AWS_REGION).generate_presigned_post(
        Bucket=settings.S3_BUCKET,
        Key=key,
        Fields={"Content-Type": body.content_type},
        Conditions=[{"Content-Type": body.content_type}, ["content-length-range", 1, MAX_BYTES]],
        ExpiresIn=600,
    )
    return SelfieUpload(key=key, **post)


def _sign(settings: Settings, key: str) -> str:
    return _s3(settings.AWS_REGION).generate_presigned_url(
        "get_object", Params={"Bucket": settings.S3_BUCKET, "Key": key}, ExpiresIn=3600
    )


async def photo_url(settings: Settings, key: str | None) -> str | None:
    if not key or not valid_selfie_key(key) or not settings.S3_BUCKET:
        return None
    try:
        return await asyncio.to_thread(_sign, settings, key)
    except SIGNING_ERRORS as exc:
        # A missing photo must not block access to a meeting or an urgent alert.
        logger.warning("Could not sign selfie (%s)", type(exc).__name__)
        return None
