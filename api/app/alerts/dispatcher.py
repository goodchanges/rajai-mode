"""Deliver saved alerts in the runner's background tasks."""

import asyncio
import logging

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import JsonValue

from app.alerts import polly, webpush
from app.config import Settings, get_settings
from app.models import Alert, Meeting
from app.store.base import Store

logger = logging.getLogger(__name__)


class AlertDispatcher:
    def __init__(
        self,
        store: Store,
        settings: Settings | None = None,
        user_lock: asyncio.Lock | None = None,
    ) -> None:
        self.store = store
        self.settings = settings or get_settings()
        self.user_lock = user_lock or asyncio.Lock()

    async def push_to_user(self, user_id: str, payload: dict[str, JsonValue]) -> list[str]:
        subscriptions = (await self.store.get_user(user_id)).push_subscriptions
        results = await webpush.send_all(subscriptions, payload)
        gone = [s for s, result in zip(subscriptions, results, strict=True) if result == "gone"]
        if gone:
            # Preserve subscriptions renewed and feedback submitted during network I/O.
            try:
                async with self.user_lock:
                    user = await self.store.get_user(user_id)
                    user.push_subscriptions = [s for s in user.push_subscriptions if s not in gone]
                    await self.store.put_user(user)
            except (BotoCoreError, ClientError) as exc:
                logger.warning("Expired subscription cleanup failed (%s)", type(exc).__name__)
        return results

    async def dispatch(self, meeting: Meeting, alert: Alert) -> None:
        meeting_id, alert_id = meeting.meeting_id, alert.alert_id
        failures: list[str] = []
        message = f"{meeting.display_name}, {alert.reason} Join now."
        try:
            key = await polly.save_alert_audio(meeting_id, alert_id, message)
            # A notification can be opened before the push service responds.
            await self.store.update_alert(meeting_id, alert_id, audio_key=key)
        except polly.AUDIO_ERRORS as exc:
            failures.append(f"audio: {type(exc).__name__}")

        payload: dict[str, JsonValue] = {
            "title": "Rajai Mode: you're needed",
            "body": alert.reason,
            "url": f"{self.settings.WEB_BASE_URL.rstrip('/')}/alerts/{meeting_id}/{alert_id}",
            "alert_id": alert_id,
            "meeting_id": meeting_id,
            "level": alert.level,
            "urgent": alert.level == "call",
        }
        results: list[str] = []
        try:
            results = await self.push_to_user(meeting.user_id, payload)
        except (BotoCoreError, ClientError) as exc:
            failures.append(f"subscriptions: {type(exc).__name__}")
        failures.extend(
            f"push {i}: {status}" for i, status in enumerate(results, 1) if status != "sent"
        )
        if failures:
            logger.warning("Alert %s delivery issues: %s", alert_id, failures)
        await self.store.update_alert(
            meeting_id,
            alert_id,
            delivery_results={"push_sent": results.count("sent"), "failures": failures},
        )
