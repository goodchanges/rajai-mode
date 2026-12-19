import asyncio
from datetime import UTC
from decimal import Decimal
from threading import local
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, ConditionBase, Key
from botocore.exceptions import ClientError
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.models import Alert, Meeting, TranscriptLine, User
from app.store.base import apply_fields


def _to_dynamo(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_to_dynamo(item) for item in value]
    if isinstance(value, dict):
        return {key: _to_dynamo(item) for key, item in value.items()}
    return value


def _from_dynamo(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value.as_tuple().exponent == 0 else float(value)
    if isinstance(value, list):
        return [_from_dynamo(item) for item in value]
    if isinstance(value, dict):
        return {key: _from_dynamo(item) for key, item in value.items()}
    return value


def _item(record: BaseModel) -> dict[str, Any]:
    data = record.model_dump(mode="json")
    if isinstance(record, Meeting):
        # The index compares timestamps as strings, so use a fixed precision and UTC.
        data["created_at"] = record.created_at.astimezone(UTC).isoformat(timespec="microseconds")
    return _to_dynamo(data)


class DynamoStore:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._worker = local()

    def _table(self, name: str) -> Any:
        # Boto3 resources must stay on the worker thread that created them.
        if not hasattr(self._worker, "dynamo"):
            session = boto3.Session(region_name=self._settings.AWS_REGION)
            self._worker.dynamo = session.resource("dynamodb")
        return self._worker.dynamo.Table(name)

    def _put(self, name: str, record: BaseModel) -> None:
        self._table(name).put_item(Item=_item(record))

    def _get[T: BaseModel](self, name: str, key: dict[str, str], model: type[T]) -> T | None:
        item = self._table(name).get_item(Key=key, ConsistentRead=True).get("Item")
        return model.model_validate(_from_dynamo(item)) if item else None

    def _query[T: BaseModel](
        self,
        name: str,
        model: type[T],
        condition: ConditionBase,
        *,
        limit: int | None = None,
        **options: Any,
    ) -> list[T]:
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")
        table = self._table(name)
        records: list[T] = []
        while limit is None or len(records) < limit:
            if limit is not None:
                options["Limit"] = limit - len(records)
            page = table.query(KeyConditionExpression=condition, **options)
            records.extend(model.model_validate(_from_dynamo(item)) for item in page["Items"])
            if not page.get("LastEvaluatedKey"):
                break
            options["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return records

    def _update[T: (Meeting, Alert)](
        self, name: str, key: dict[str, str], model: type[T], fields: dict[str, object]
    ) -> T | None:
        current = self._get(name, key, model)
        if current is None or not fields:
            return current
        data = _item(apply_fields(current, fields))
        # Write only changed fields so delivery updates cannot overwrite feedback.
        changed = list(fields)
        if "display_name" in fields:
            changed.append("bot_name")
        names = {f"#f{i}": field for i, field in enumerate(changed)}
        values = {f":v{i}": data[field] for i, field in enumerate(changed)}
        assignments = ", ".join(f"#f{i} = :v{i}" for i in range(len(changed)))
        try:
            response = self._table(name).update_item(
                Key=key,
                ConditionExpression=Attr("meeting_id").exists(),
                UpdateExpression=f"SET {assignments}",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ReturnValues="ALL_NEW",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return None
            raise
        return model.model_validate(_from_dynamo(response["Attributes"]))

    async def create_meeting(self, meeting: Meeting) -> Meeting:
        await asyncio.to_thread(self._put, self._settings.TABLE_MEETINGS, meeting)
        return meeting

    async def get_meeting(self, meeting_id: str) -> Meeting | None:
        return await asyncio.to_thread(
            self._get, self._settings.TABLE_MEETINGS, {"meeting_id": meeting_id}, Meeting
        )

    async def list_meetings(self, user_id: str) -> list[Meeting]:
        return await asyncio.to_thread(
            self._query,
            self._settings.TABLE_MEETINGS,
            Meeting,
            Key("user_id").eq(user_id),
            IndexName="user_id-created_at",
            ScanIndexForward=False,
        )

    async def update_meeting(self, meeting_id: str, **fields: object) -> Meeting | None:
        return await asyncio.to_thread(
            self._update, self._settings.TABLE_MEETINGS, {"meeting_id": meeting_id}, Meeting, fields
        )

    def _append_lines(self, lines: list[TranscriptLine]) -> None:
        table = self._table(self._settings.TABLE_TRANSCRIPT)
        with table.batch_writer(overwrite_by_pkeys=["meeting_id", "seq"]) as batch:
            for line in lines:
                batch.put_item(Item=_item(line))

    async def append_transcript_lines(self, lines: list[TranscriptLine]) -> None:
        if lines:
            await asyncio.to_thread(self._append_lines, lines)

    async def get_transcript(
        self, meeting_id: str, after_seq: int = -1, limit: int = 500
    ) -> list[TranscriptLine]:
        return await asyncio.to_thread(
            self._query,
            self._settings.TABLE_TRANSCRIPT,
            TranscriptLine,
            Key("meeting_id").eq(meeting_id) & Key("seq").gt(after_seq),
            limit=limit,
            ConsistentRead=True,
        )

    async def put_alert(self, alert: Alert) -> None:
        await asyncio.to_thread(self._put, self._settings.TABLE_ALERTS, alert)

    async def get_alert(self, meeting_id: str, alert_id: str) -> Alert | None:
        key = {"meeting_id": meeting_id, "alert_id": alert_id}
        return await asyncio.to_thread(self._get, self._settings.TABLE_ALERTS, key, Alert)

    async def list_alerts(self, meeting_id: str) -> list[Alert]:
        return await asyncio.to_thread(
            self._query,
            self._settings.TABLE_ALERTS,
            Alert,
            Key("meeting_id").eq(meeting_id),
            ConsistentRead=True,
        )

    def _count_alerts(self, meeting_id: str) -> int:
        # Only counts cross the network, including when a meeting spans multiple pages.
        table = self._table(self._settings.TABLE_ALERTS)
        options: dict[str, Any] = {}
        total = 0
        while True:
            page = table.query(
                KeyConditionExpression=Key("meeting_id").eq(meeting_id),
                Select="COUNT",
                ConsistentRead=True,
                **options,
            )
            total += page["Count"]
            if not page.get("LastEvaluatedKey"):
                return total
            options["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    async def count_alerts(self, meeting_id: str) -> int:
        return await asyncio.to_thread(self._count_alerts, meeting_id)

    async def update_alert(self, meeting_id: str, alert_id: str, **fields: object) -> Alert | None:
        key = {"meeting_id": meeting_id, "alert_id": alert_id}
        return await asyncio.to_thread(
            self._update, self._settings.TABLE_ALERTS, key, Alert, fields
        )

    async def get_user(self, user_id: str) -> User:
        user = await asyncio.to_thread(
            self._get, self._settings.TABLE_USERS, {"user_id": user_id}, User
        )
        return user or User(user_id=user_id)

    async def put_user(self, user: User) -> None:
        validated = User.model_validate(user.model_dump())
        await asyncio.to_thread(self._put, self._settings.TABLE_USERS, validated)
