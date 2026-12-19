"""Preview demo data in DynamoDB. Pass exactly --yes to delete the listed rows."""

import argparse
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import BotoCoreError, ClientError

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings, get_settings


def _keys(table: Any, meeting_id: str, sort_key: str) -> Iterator[dict[str, Any]]:
    params = {
        "KeyConditionExpression": Key("meeting_id").eq(meeting_id),
        "ConsistentRead": True,
        "ProjectionExpression": "meeting_id, #sort",
        "ExpressionAttributeNames": {"#sort": sort_key},
    }
    while True:
        page = table.query(**params)
        yield from page["Items"]
        if not page.get("LastEvaluatedKey"):
            break
        params["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _demo_ids(table: Any) -> list[str]:
    # Use the base table for a consistent view, even just after a meeting ends.
    params = {
        "FilterExpression": Attr("user_id").eq("demo"),
        "ProjectionExpression": "meeting_id",
        "ConsistentRead": True,
    }
    ids = []
    while True:
        page = table.scan(**params)
        ids.extend(item["meeting_id"] for item in page["Items"])
        if not page.get("LastEvaluatedKey"):
            return ids
        params["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def reset(settings: Settings, *, yes: bool = False) -> None:
    tables = [settings.TABLE_MEETINGS, settings.TABLE_TRANSCRIPT, settings.TABLE_ALERTS]
    if len({*tables, settings.TABLE_USERS}) != 4:
        raise ValueError("Meeting, transcript, alerts and user tables must be distinct.")
    db = boto3.Session(region_name=settings.AWS_REGION).resource("dynamodb")
    meetings, transcript, alerts = (db.Table(name) for name in tables)
    ids = _demo_ids(meetings)
    lines = notifications = 0
    for meeting_id in ids:
        # Keep the parent until both child batches finish so a retry can find them.
        for table, sort_key in ((transcript, "seq"), (alerts, "alert_id")):
            keys = list(_keys(table, meeting_id, sort_key))
            if sort_key == "seq":
                lines += len(keys)
            else:
                notifications += len(keys)
            if yes and keys:
                with table.batch_writer() as batch:
                    for key in keys:
                        batch.delete_item(Key=key)
        if yes:
            meetings.delete_item(
                Key={"meeting_id": meeting_id}, ConditionExpression=Attr("user_id").eq("demo")
            )
    verb = "Deleted" if yes else "Dry run. Would delete"
    print(
        f"{verb} {len(ids)} meetings, {lines} transcript lines and {notifications} alerts for demo."
    )
    print("The user record and push subscriptions are preserved.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--yes", action="store_true", help="Delete the demo rows from DynamoDB.")
    args = parser.parse_args(argv)
    try:
        reset(get_settings(), yes=args.yes)
    except (BotoCoreError, ClientError, ValueError) as exc:
        print(f"Reset failed ({type(exc).__name__}). Check AWS permissions and table settings.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
