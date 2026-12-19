import asyncio
import logging
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import JsonValue

from app.alerts import dispatcher, polly, webpush
from app.alerts.dispatcher import AlertDispatcher
from app.config import Settings
from app.models import Alert, Level, Meeting, User
from app.store.memory import MemoryStore
from scripts import test_push


@pytest.fixture
def meeting() -> Meeting:
    return Meeting(meeting_id="m", user_id="sam", display_name="Sam")


@pytest.fixture
async def store() -> MemoryStore:
    store = MemoryStore()
    await store.put_user(
        User(
            user_id="sam",
            push_subscriptions=[{"endpoint": f"https://push.test/{i}"} for i in range(3)],
        )
    )
    return store


def make_alert(level: Level) -> Alert:
    return Alert(
        meeting_id="m",
        alert_id="a",
        level=level,
        rule="Need my update",
        reason="Your lead asked for an update.",
        quote="Sam, any updates?",
        at_s=15,
    )


@pytest.mark.parametrize("level, urgent", [("call", True), ("notify", False)])
async def test_push_finishes_before_polly(
    monkeypatch: pytest.MonkeyPatch,
    store: MemoryStore,
    meeting: Meeting,
    level: Level,
    urgent: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    alert = make_alert(level)
    await store.put_alert(alert)
    audio = AsyncMock(return_value="alerts/m/a.mp3")
    monkeypatch.setattr(polly, "save_alert_audio", audio)
    attempted = []

    async def send(subscription: webpush.Subscription, payload: dict[str, JsonValue]) -> str:
        saved = await store.get_alert("m", "a")
        assert saved and saved.audio_key is None
        assert payload == {
            "title": "Rajai Mode: you're needed",
            "body": alert.reason,
            "url": "https://web.test/alerts/m/a",
            "alert_id": "a",
            "meeting_id": "m",
            "level": level,
            "urgent": urgent,
        }
        endpoint = subscription["endpoint"]
        attempted.append(endpoint)
        if endpoint == "https://push.test/0":
            raise RuntimeError("private push URL")
        if endpoint == "https://push.test/1":
            return "gone"
        await store.update_alert("m", "a", feedback="down")
        await asyncio.sleep(0)  # Give any concurrent synthesis task a chance to run.
        audio.assert_not_called()
        return "sent"

    monkeypatch.setattr(webpush, "send_push", send)
    settings = Settings(WEB_BASE_URL="https://web.test/", _env_file=None)
    await AlertDispatcher(store, settings).dispatch(meeting, alert)
    audio.assert_awaited_once_with("m", "a", "Sam, Your lead asked for an update. Join now.")
    assert sorted(attempted) == [f"https://push.test/{i}" for i in range(3)]
    saved = await store.get_alert("m", "a")
    assert saved and saved.feedback == "down" and saved.audio_key == "alerts/m/a.mp3"
    assert saved.delivery_results == {
        "push_sent": 1,
        "failures": ["push 1: RuntimeError", "push 2: gone"],
    }
    assert "Meeting m alert=a delivery push_sent=1 audio_saved=True" in caplog.text
    assert "push 1: RuntimeError" in caplog.text and "push 2: gone" in caplog.text
    for private in (alert.quote, alert.reason, "private push URL", "https://push.test/"):
        assert private not in caplog.text
    assert (await store.get_user("sam")).push_subscriptions == [
        {"endpoint": "https://push.test/0"},
        {"endpoint": "https://push.test/2"},
    ]


async def test_audio_error_does_not_block_push(
    monkeypatch: pytest.MonkeyPatch,
    store: MemoryStore,
    meeting: Meeting,
    caplog: pytest.LogCaptureFixture,
) -> None:
    alert = make_alert("notify")
    await store.put_alert(alert)
    push = AsyncMock(return_value="sent")
    caplog.set_level(logging.INFO)
    sent_at = alert.created_at + timedelta(milliseconds=125)
    monkeypatch.setattr(dispatcher, "utc_now", lambda: sent_at)

    async def fail_audio(meeting_id: str, alert_id: str, message: str) -> str:
        assert push.await_count == 3
        assert "Meeting m alert=a push_sent=3 creation_to_push_ms=125" in caplog.messages
        raise OSError("private")

    monkeypatch.setattr(polly, "save_alert_audio", fail_audio)
    monkeypatch.setattr(webpush, "send_push", push)
    await AlertDispatcher(store).dispatch(meeting, alert)
    saved = await store.get_alert("m", "a")
    assert saved and saved.audio_key is None
    assert saved.delivery_results == {"push_sent": 3, "failures": ["audio: OSError"]}
    assert "Meeting m alert=a delivery push_sent=3 audio_saved=False" in caplog.text
    assert "audio: OSError" in caplog.text and "private" not in caplog.text


async def test_audio_without_subscriptions(
    monkeypatch: pytest.MonkeyPatch, meeting: Meeting, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    alert = make_alert("call")
    await store.put_alert(alert)
    monkeypatch.setattr(polly, "save_alert_audio", AsyncMock(return_value="alerts/m/a.mp3"))
    await AlertDispatcher(store).dispatch(meeting, alert)
    saved = await store.get_alert("m", "a")
    assert saved and saved.audio_key == "alerts/m/a.mp3"
    assert saved.delivery_results == {"push_sent": 0, "failures": []}
    assert "Meeting m alert=a delivery push_sent=0 audio_saved=True failures=[]" in caplog.messages


async def test_renewed_device_and_feedback_survive_cleanup(
    store: MemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = asyncio.Lock()

    async def send(subscription: webpush.Subscription, payload: dict[str, JsonValue]) -> str:
        if subscription["endpoint"] != "https://push.test/0":
            return "sent"
        async with lock:
            user = await store.get_user("sam")
            user.push_subscriptions[0]["keys"] = {"auth": "new"}
            user.recent_thumbs_down.append({"rule": "new feedback"})
            await store.put_user(user)
        return "gone"

    monkeypatch.setattr(webpush, "send_push", send)
    async with asyncio.timeout(2):
        await AlertDispatcher(store, user_lock=lock).push_to_user("sam", {})
    user = await store.get_user("sam")
    assert user.push_subscriptions[0]["keys"] == {"auth": "new"}
    assert user.recent_thumbs_down == [{"rule": "new feedback"}]


async def test_push_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = MemoryStore()
    await store.put_user(User(push_subscriptions=[{"endpoint": "first"}, {"endpoint": "second"}]))
    monkeypatch.setattr(test_push, "get_store", lambda: store)
    send = AsyncMock(side_effect=["gone", "sent"])
    monkeypatch.setattr(webpush, "send_push", send)
    assert await test_push.main() == 1
    assert send.await_count == 2
    assert capsys.readouterr().out.splitlines() == [
        "Subscription 1: gone",
        "Subscription 2: sent",
        "Sent 1/2",
    ]
