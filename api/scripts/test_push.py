"""Run from api/ with python -m scripts.test_push to test saved demo devices."""

import asyncio
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.alerts import webpush
from app.config import get_settings
from app.store import get_store


async def main() -> int:
    settings = get_settings()
    user = await get_store().get_user("demo")
    results = await webpush.send_all(
        user.push_subscriptions,
        {
            "title": "Rajai Mode: test notification",
            "body": "Web push is working.",
            "url": settings.WEB_BASE_URL,
            "alert_id": "test",
            "meeting_id": "test",
            "level": "notify",
            "urgent": False,
        },
    )
    if not results:
        print(f"No saved subscriptions for demo (STORE={settings.STORE}).")
        return 0
    for index, status in enumerate(results, 1):
        print(f"Subscription {index}: {status}")
    print(f"Sent {results.count('sent')}/{len(results)}")
    return int(any(result != "sent" for result in results))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
