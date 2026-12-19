import base64
import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from moto import mock_aws

from app import selfies
from app.config import get_settings
from app.main import create_app
from app.models import Alert, Meeting, TranscriptLine
from app.store import DynamoStore, get_store
from app.store.memory import MemoryStore

LIVE = {
    "display_name": "Sam",
    "nicknames": ["Sammy"],
    "rules": [],
    "source_kind": "live",
    "meeting_url": "https://meet.google.com/abc-defg-hij",
}


@pytest.fixture
def store() -> MemoryStore:
    return MemoryStore()


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> AsyncIterator[AsyncClient]:
    settings = get_settings()
    monkeypatch.setattr(settings, "STORE", "memory")
    monkeypatch.setattr(settings, "API_KEY", "test-key")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "test-public-key")
    app = create_app()
    app.dependency_overrides[get_store] = lambda: store
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        http.headers["X-API-Key"] = "test-key"
        yield http


async def test_only_config_and_health_are_public(client: AsyncClient) -> None:
    del client.headers["X-API-Key"]
    assert (await client.get("/public-config")).json() == {"vapid_public_key": "test-public-key"}
    assert (await client.get("/health")).status_code == 200
    for method, path in [
        ("POST", "/uploads/selfie"),
        ("POST", "/meetings"),
        ("GET", "/meetings"),
        ("GET", "/meetings/m"),
        ("GET", "/meetings/m/transcript"),
        ("GET", "/meetings/m/alerts"),
        ("POST", "/meetings/m/alerts/a/feedback"),
        ("GET", "/users/me"),
        ("POST", "/users/me/push-subscriptions"),
        ("DELETE", "/users/me/push-subscriptions"),
    ]:
        response = await client.request(method, path)
        assert response.status_code == 401, (method, path)


@pytest.fixture
def media_bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    settings = get_settings()
    monkeypatch.setattr(settings, "S3_BUCKET", "rajai-test-media")
    selfies._s3.cache_clear()
    with mock_aws():
        try:
            yield settings.S3_BUCKET
        finally:
            selfies._s3.cache_clear()


@pytest.mark.parametrize(
    "content_type, extension", [("image/jpeg", "jpg"), ("image/png", "png"), ("image/webp", "webp")]
)
async def test_selfie_policy(
    client: AsyncClient, media_bucket: str, content_type: str, extension: str
) -> None:
    response = await client.post("/uploads/selfie", json={"content_type": content_type})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    upload = response.json()
    assert set(upload) == {"url", "fields", "key"}
    assert urlsplit(upload["url"]).hostname == f"{media_bucket}.s3.ap-southeast-2.amazonaws.com"
    key, fields = upload["key"], upload["fields"]
    assert key.startswith("selfies/demo/") and key.endswith(f".{extension}")
    assert UUID(key.split("/")[-1].split(".")[0]).version == 4
    assert fields["key"] == key and fields["Content-Type"] == content_type
    conditions = json.loads(base64.b64decode(fields["policy"]))["conditions"]
    assert {"bucket": media_bucket} in conditions and {"key": key} in conditions
    assert {"Content-Type": content_type} in conditions
    assert ["content-length-range", 1, 5 * 1024 * 1024] in conditions


@pytest.mark.parametrize("content_type", ["image/svg+xml", "image/gif", "text/plain", "image/jpg"])
async def test_selfie_rejects_unsupported_type(client: AsyncClient, content_type: str) -> None:
    response = await client.post("/uploads/selfie", json={"content_type": content_type})
    assert response.status_code == 422


async def test_selfie_urls_and_dashboard_count(
    client: AsyncClient, store: MemoryStore, media_bucket: str
) -> None:
    post = await client.post("/uploads/selfie", json={"content_type": "image/webp"})
    key = post.json()["key"]
    created = await client.post(
        "/meetings",
        json={
            "display_name": "Sam",
            "meeting_url": "https://teams.live.com/meet/12345",
            "selfie_key": key,
            "selfie_url": "https://other.invalid/",
        },
    )
    assert created.status_code == 201 and created.json()["selfie_key"] == key
    meeting_id = created.json()["meeting_id"]
    alert = Alert(
        meeting_id=meeting_id, level="call", rule="Update", reason="Help", quote="Sam?", at_s=1
    )
    await store.put_alert(alert)
    await store.put_alert(alert.model_copy(update={"meeting_id": "other"}))
    path = f"/meetings/{meeting_id}"
    dashboard = await client.get("/meetings")
    assert dashboard.json()[0]["alert_count"] == 1
    assert "quote" not in dashboard.json()[0]
    for response in [
        dashboard,
        await client.get(path),
        await client.get(f"{path}/alerts/{alert.alert_id}"),
    ]:
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        data = response.json()[0] if response is dashboard else response.json()
        url = urlsplit(data["selfie_url"])
        assert url.hostname == f"{media_bucket}.s3.ap-southeast-2.amazonaws.com"
        assert url.scheme == "https" and url.path == f"/{key}"
        query = parse_qs(url.query)
        assert query["X-Amz-Expires"] == ["3600"] and query["X-Amz-Signature"]
    saved = await store.get_meeting(meeting_id)
    assert saved and saved.selfie_key == key and "selfie_url" not in saved.model_dump()


async def test_signing_failure_keeps_meeting_available(
    client: AsyncClient,
    store: MemoryStore,
    media_bucket: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(selfies, "_s3", Mock(side_effect=RuntimeError("private provider details")))
    response = await client.post("/uploads/selfie", json={"content_type": "image/png"})
    assert response.status_code == 503
    await store.create_meeting(
        Meeting(meeting_id="m", display_name="Sam", selfie_key="selfies/demo/a.png")
    )
    detail = await client.get("/meetings/m")
    assert detail.status_code == 200 and detail.json().get("selfie_url") is None
    assert "private provider details" not in caplog.text + response.text + detail.text


async def test_create_and_read_server_owned_fields(client: AsyncClient) -> None:
    payload = {
        **LIVE,
        "bot_name": "Just Sam",
        "user_id": "another-user",
        "meeting_id": "forged",
        "status": "live",
        "auto_mode": True,
        "start_at": "2099-01-01T05:30:00+05:30",
        "rules": [{"id": "client", "text": "Ask for my update", "level": "call"}],
    }
    response = await client.post("/meetings", json=payload)
    assert response.status_code == 201
    meeting = response.json()
    meeting_id = meeting["meeting_id"]
    assert UUID(meeting_id).version == 4 and UUID(meeting_id).hex == meeting_id
    assert meeting["user_id"] == "demo"
    assert meeting["status"] == "scheduled"
    assert meeting["auto_mode"] is False
    assert meeting["bot_name"] == "Sam - AI notetaker"
    assert meeting["nicknames"] == ["Sammy"]
    assert meeting["rules"][0]["id"] and meeting["rules"][0]["id"] != "client"
    assert datetime.fromisoformat(meeting["created_at"]).tzinfo is not None
    assert datetime.fromisoformat(meeting["start_at"]) == datetime(2099, 1, 1, tzinfo=UTC)
    assert (await client.get(f"/meetings/{meeting_id}")).json() == meeting


async def test_replay_without_url_and_newest_first(client: AsyncClient, store: MemoryStore) -> None:
    payload = {
        "display_name": "Sam",
        "source_kind": "replay_transcript",
        "replay_name": "demo",
        "rules": [],
        "nicknames": [],
        "start_at": None,
    }
    response = await client.post("/meetings", json=payload)
    assert response.status_code == 201
    created = response.json()
    assert created["auto_mode"] is True
    assert created["start_at"] is None
    await store.create_meeting(
        Meeting(meeting_id="old", display_name="Sam", created_at=datetime(2000, 1, 1, tzinfo=UTC))
    )
    await store.create_meeting(Meeting(meeting_id="foreign", user_id="other", display_name="Pat"))
    meetings = (await client.get("/meetings")).json()
    assert [item["meeting_id"] for item in meetings] == [created["meeting_id"], "old"]


@pytest.mark.parametrize(
    "host",
    [
        "meet.google.com",
        "zoom.us",
        "us02web.zoom.us",
        "teams.microsoft.com",
        "teams.live.com",
        "teams.cloud.microsoft",
    ],
)
async def test_live_hosts(client: AsyncClient, host: str) -> None:
    payload = {**LIVE, "meeting_url": f"https://{host}/join"}
    assert (await client.post("/meetings", json=payload)).status_code == 201


@pytest.mark.parametrize(
    "invalid",
    [
        {"selfie_key": "selfies/other/file.png"},
        {"selfie_key": "selfies/demo/"},
        {"selfie_key": "selfies/demo/../other/file.png"},
        {"selfie_key": "alerts/m/a.mp3"},
        {"display_name": ""},
        {"display_name": "x" * 41},
        {"rules": [{"text": "Wake me", "level": "notify"}] * 11},
        {"rules": [{"text": "xy", "level": "call"}]},
        {"rules": [{"text": "x" * 301, "level": "summary"}]},
        {"rules": [{"text": "Wake me", "level": "unknown"}]},
        {"start_at": "2099-01-01T00:00:00"},
        {"start_at": 4070908800},
        {"start_at": (datetime.now(UTC) - timedelta(minutes=6)).isoformat()},
        {"meeting_url": None},
        {"meeting_url": "http://meet.google.com/abc"},
        {"meeting_url": "https://fakezoom.us/abc"},
        {"meeting_url": "https://meet.google.com.example.org/abc"},
        {"meeting_url": "https://zoom.us@evil.example/abc"},
        {"meeting_url": "https://zoom.us\\@unlisted.invalid/abc"},
        {"meeting_url": "https:///zoom.us/abc"},
        {"meeting_url": "https://-bad.zoom.us/abc"},
        {"meeting_url": "https://room..zoom.us/abc"},
        {"display_name": "   "},
        {"source_kind": "replay_audio"},
        {"source_kind": "invalid"},
    ],
)
async def test_invalid_meeting(client: AsyncClient, invalid: dict[str, object]) -> None:
    response = await client.post("/meetings", json={**LIVE, **invalid})
    assert response.status_code == 422
    assert (await client.get("/meetings")).json() == []


async def test_transcript_paging(client: AsyncClient, store: MemoryStore) -> None:
    await store.create_meeting(Meeting(meeting_id="m", display_name="Sam"))
    await store.append_transcript_lines(
        [
            TranscriptLine(meeting_id=mid, seq=i, text=str(i), start_s=i, end_s=i + 0.5)
            for mid, i in [("m", 2), ("m", 0), ("other", 0), ("m", 1)]
        ]
    )
    path = "/meetings/m/transcript"
    first = (await client.get(path, params={"limit": 2})).json()
    assert [line["seq"] for line in first] == [0, 1]
    second = (await client.get(path, params={"after_seq": 1})).json()
    assert [line["seq"] for line in second] == [2]
    assert (await client.get(path, params={"after_seq": 2})).json() == []


async def test_feedback_keeps_latest_twenty_down_votes(
    client: AsyncClient, store: MemoryStore
) -> None:
    await store.create_meeting(Meeting(meeting_id="m", display_name="Sam"))
    history = []
    for i in range(22):
        alert = Alert(
            meeting_id="m",
            alert_id=f"2026-01-01T00:00:{i:02}.000Z-abcd",
            level="call",
            rule=f"rule {i}",
            reason=f"reason {i}",
            quote=f"quote {i}",
            at_s=i,
        )
        await store.put_alert(alert)
        verdict = "up" if i == 21 else "down"
        response = await client.post(
            f"/meetings/m/alerts/{alert.alert_id}/feedback", json={"verdict": verdict}
        )
        assert response.status_code == 200
        assert response.json()["feedback"] == verdict
        if verdict == "down":
            history.append({"rule": alert.rule, "quote": alert.quote, "reason": alert.reason})
    alerts = (await client.get("/meetings/m/alerts")).json()
    assert len(alerts) == 22
    assert {a["alert_id"] for a in alerts if a["feedback"] == "up"} == {alert.alert_id}
    assert (await client.get("/users/me")).json()["recent_thumbs_down"] == history[-20:]


async def test_missing_meeting_or_alert(client: AsyncClient, store: MemoryStore) -> None:
    for path in ["/meetings/m", "/meetings/m/transcript", "/meetings/m/alerts"]:
        assert (await client.get(path)).status_code == 404
    await store.create_meeting(Meeting(meeting_id="m", display_name="Sam"))
    response = await client.post("/meetings/m/alerts/missing/feedback", json={"verdict": "down"})
    assert response.status_code == 404
    assert (await client.get("/users/me")).json()["recent_thumbs_down"] == []


async def test_push_subscriptions_by_endpoint(client: AsyncClient) -> None:
    path = "/users/me/push-subscriptions"
    first = {
        "endpoint": "https://push.example.org/a",
        "expirationTime": None,
        "keys": {"p256dh": "public", "auth": "first"},
    }
    second = {**first, "endpoint": "https://push.example.org/b"}
    refreshed = {**first, "keys": {"p256dh": "public", "auth": "updated"}}
    for sub in (first, second, refreshed):
        assert (await client.post(path, json=sub)).status_code == 200
    subscriptions = (await client.get("/users/me")).json()["push_subscriptions"]
    assert len(subscriptions) == 2
    assert {s["endpoint"]: s["keys"]["auth"] for s in subscriptions} == {
        first["endpoint"]: "updated",
        second["endpoint"]: "first",
    }
    deleted = await client.request("DELETE", path, json={"endpoint": first["endpoint"]})
    assert deleted.status_code == 200
    remaining = (await client.get("/users/me")).json()["push_subscriptions"]
    assert [s["endpoint"] for s in remaining] == [second["endpoint"]]


async def test_other_user_meetings_are_not_accessible(
    client: AsyncClient, store: MemoryStore
) -> None:
    await store.create_meeting(Meeting(meeting_id="other", user_id="other", display_name="Alex"))
    for suffix in ("", "/alerts", "/transcript"):
        assert (await client.get(f"/meetings/other{suffix}")).status_code == 404


async def test_invalid_push_and_paging_requests(client: AsyncClient, store: MemoryStore) -> None:
    await store.create_meeting(Meeting(meeting_id="m", display_name="Sam"))
    assert (await client.get("/meetings/m/transcript?limit=0")).status_code == 422
    assert (await client.get("/meetings/m/transcript?after_seq=-2")).status_code == 422
    path = "/users/me/push-subscriptions"
    assert (
        await client.post(path, json={"endpoint": "https://push.example.org/a"})
    ).status_code == 422
    sub = {"endpoint": "http://push.example.org/a", "keys": {"p256dh": "key", "auth": "auth"}}
    assert (await client.post(path, json=sub)).status_code == 422
    assert (await store.get_user("demo")).push_subscriptions == []


async def test_maximum_rules_and_recent_start_time(client: AsyncClient) -> None:
    body = {
        **LIVE,
        "display_name": "x" * 40,
        "rules": [{"level": "notify", "text": "x" * 300}] * 10,
        "start_at": (datetime.now(UTC) - timedelta(minutes=4)).isoformat(),
    }
    response = await client.post("/meetings", json=body)
    assert response.status_code == 201
    assert len({rule["id"] for rule in response.json()["rules"]}) == 10


def test_store_selection_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    try:
        for kind, implementation in [("memory", MemoryStore), ("dynamo", DynamoStore)]:
            get_store.cache_clear()
            monkeypatch.setattr(settings, "STORE", kind)
            selected = get_store()
            assert isinstance(selected, implementation)
            assert selected is get_store()
    finally:
        get_store.cache_clear()
