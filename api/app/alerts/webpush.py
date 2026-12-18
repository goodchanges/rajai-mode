"""Send encrypted Web Push messages without exposing device URLs or keys."""

import asyncio
import json
from typing import Literal

from pydantic import JsonValue
from pywebpush import WebPushException, webpush

from app.config import get_settings

type Subscription = dict[str, JsonValue]


async def send_push(
    subscription: Subscription, payload: dict[str, JsonValue]
) -> Literal["sent", "gone"]:
    settings = get_settings()
    try:
        await asyncio.to_thread(
            webpush,
            subscription_info=subscription,
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=300,
            headers={"Urgency": "high"},
            timeout=10,
        )
    except WebPushException as exc:
        if exc.status_code in (404, 410):
            return "gone"
        raise
    return "sent"


async def send_all(subscriptions: list[Subscription], payload: dict[str, JsonValue]) -> list[str]:
    """Return one safe result per subscription in input order."""

    results = await asyncio.gather(
        *(send_push(item, payload) for item in subscriptions), return_exceptions=True
    )
    return [_status(result) for result in results]


def _status(result: str | BaseException) -> str:
    if isinstance(result, str):
        return result
    if not isinstance(result, Exception):
        raise result
    # Messages can include private subscription URLs and push service response bodies.
    if isinstance(result, WebPushException) and result.status_code:
        return f"HTTP {result.status_code}"
    return type(result).__name__
