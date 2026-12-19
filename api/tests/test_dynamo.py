import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
import pytest
from moto import mock_aws

from app.config import Settings
from app.models import Alert, Meeting, Rule, TranscriptLine, User
from app.store.dynamo import DynamoStore


@pytest.fixture
def store() -> Iterator[DynamoStore]:
    settings = Settings(STORE="dynamo", AWS_REGION="ap-southeast-2", _env_file=None)
    with mock_aws():
        db = boto3.Session(region_name=settings.AWS_REGION).resource("dynamodb")
        for name, partition, sort in [
            (settings.TABLE_MEETINGS, "meeting_id", None),
            (settings.TABLE_TRANSCRIPT, "meeting_id", "seq"),
            (settings.TABLE_ALERTS, "meeting_id", "alert_id"),
            (settings.TABLE_USERS, "user_id", None),
        ]:
            attrs = [{"AttributeName": partition, "AttributeType": "S"}]
            keys = [{"AttributeName": partition, "KeyType": "HASH"}]
            options: dict[str, Any] = {}
            if sort:
                attrs.append(
                    {"AttributeName": sort, "AttributeType": "N" if sort == "seq" else "S"}
                )
                keys.append({"AttributeName": sort, "KeyType": "RANGE"})
            if name == settings.TABLE_MEETINGS:
                attrs.extend(
                    [
                        {"AttributeName": "user_id", "AttributeType": "S"},
                        {"AttributeName": "created_at", "AttributeType": "S"},
                    ]
                )
                options["GlobalSecondaryIndexes"] = [
                    {
                        "IndexName": "user_id-created_at",
                        "KeySchema": [
                            {"AttributeName": "user_id", "KeyType": "HASH"},
                            {"AttributeName": "created_at", "KeyType": "RANGE"},
                        ],
                        "Projection": {"ProjectionType": "ALL"},
                    }
                ]
            db.create_table(
                TableName=name,
                BillingMode="PAY_PER_REQUEST",
                KeySchema=keys,
                AttributeDefinitions=attrs,
                **options,
            )
        yield DynamoStore(settings)


async def test_meeting_index_and_updates(store: DynamoStore) -> None:
    start = datetime(2026, 12, 18, tzinfo=UTC)
    old = Meeting(
        meeting_id="a",
        display_name="Sam",
        created_at=start,
        rules=[Rule(id="r", text="Wake me", level="call")],
    )
    new = Meeting(meeting_id="b", display_name="Pat", created_at=start + timedelta(milliseconds=1))
    await store.create_meeting(new)
    await store.create_meeting(old)
    await store.create_meeting(Meeting(meeting_id="c", display_name="Lee", user_id="other"))
    assert await store.list_meetings("demo") == [new, old]
    assert await store.list_meetings("unknown") == []
    assert await store.get_meeting("a") == old
    updated = await store.update_meeting(
        "a", status="live", joined_at=start, display_name="Sammy", t0=1797660869.124
    )
    assert updated is not None and updated.status == "live"
    assert updated.rules == old.rules and updated.joined_at == start
    assert updated.bot_name == "Sammy - AI notetaker"
    assert updated.t0 == 1797660869.124
    assert await store.get_meeting("a") == updated
    assert await store.update_meeting("missing", status="failed") is None
    assert await store.get_meeting("missing") is None


async def test_transcript_batches_and_pages(store: DynamoStore) -> None:
    lines = [
        TranscriptLine(
            meeting_id="m",
            seq=i,
            text=str(i),
            start_s=i + 0.125,
            end_s=i + 0.875,
            segment_id=f"s{i}",
        )
        for i in range(30)
    ]
    await store.append_transcript_lines(
        [*reversed(lines), lines[0].model_copy(update={"meeting_id": "other"})]
    )
    assert await store.get_transcript("m", limit=5) == lines[:5]
    assert await store.get_transcript("m", after_seq=4, limit=10) == lines[5:15]
    assert await store.get_transcript("m", after_seq=14) == lines[15:]
    assert await store.get_transcript("m", after_seq=29) == []


async def test_transcript_continues_across_dynamodb_page_boundary(store: DynamoStore) -> None:
    lines = [
        TranscriptLine(meeting_id="m", seq=i, text="x" * 280_000, start_s=i, end_s=i + 1)
        for i in range(5)
    ]
    await store.append_transcript_lines(lines)
    assert [line.seq for line in await store.get_transcript("m", limit=4)] == [0, 1, 2, 3]
    assert await store.get_transcript("m") == lines


async def test_alert_order_feedback_and_nested_numbers(store: DynamoStore) -> None:
    alert = Alert(
        meeting_id="m",
        level="notify",
        rule="Check in",
        reason="Question",
        quote="Sam?",
        at_s=4.25,
        delivery_results={"elapsed": [0.125, 2]},
    )
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z-[0-9a-f]{4}", alert.alert_id)
    earlier = alert.model_copy(update={"alert_id": "2000-01-01T00:00:00.000Z-1234"})
    await store.put_alert(alert)
    await store.put_alert(earlier)
    await store.put_alert(alert.model_copy(update={"meeting_id": "other"}))
    assert await store.list_alerts("m") == [earlier, alert]
    assert await store.count_alerts("m") == 2
    assert await store.count_alerts("missing") == 0
    assert await store.get_alert("m", alert.alert_id) == alert
    assert await store.get_alert("other", earlier.alert_id) is None
    updated = await store.update_alert("m", alert.alert_id, feedback="down")
    assert updated is not None and updated.feedback == "down"
    assert updated.at_s == 4.25 and updated.delivery_results == alert.delivery_results
    assert await store.list_alerts("m") == [earlier, updated]
    assert await store.update_alert("m", "absent", feedback="up") is None


async def test_user_default_and_history_cap(store: DynamoStore) -> None:
    user = await store.get_user("new")
    assert user == User(user_id="new")
    entries = [{"rule": str(i), "reason": "Question", "quote": "Sam?"} for i in range(25)]
    user.recent_thumbs_down.extend(entries)
    user.push_subscriptions.append({"endpoint": "https://push.example.org/a"})
    await store.put_user(user)
    restored = await store.get_user("new")
    assert restored.push_subscriptions == user.push_subscriptions
    assert restored.recent_thumbs_down == entries[-20:]
