"""Independent, bounded readiness probes. Never expose provider responses."""

import asyncio
import logging
from collections.abc import Awaitable

import boto3
from botocore.config import Config

from app.config import API_DIR, Settings
from app.store import Store
from app.vexa_client import VexaClient

logger = logging.getLogger(__name__)
PROBE_TIMEOUT_S = 12
AWS_CONFIG = Config(connect_timeout=3, read_timeout=7, retries={"total_max_attempts": 1})


def _bucket(settings: Settings) -> None:
    client = boto3.Session(region_name=settings.AWS_REGION).client("s3", config=AWS_CONFIG)
    client.head_bucket(Bucket=settings.S3_BUCKET)


def _fast_model(settings: Settings) -> None:
    client = boto3.Session(region_name=settings.AWS_REGION).client(
        "bedrock-runtime", config=AWS_CONFIG
    )
    client.converse(
        modelId=settings.BEDROCK_FAST_MODEL_ID,
        messages=[{"role": "user", "content": [{"text": "Say OK."}]}],
        inferenceConfig={"maxTokens": 1, "temperature": 0},
    )


async def _probe(name: str, request: Awaitable[object]) -> bool:
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_S):
            await request
        return True
    except Exception as exc:  # noqa: BLE001 - Report every independent probe even when one fails.
        logger.warning("Readiness check %s failed (%s)", name, type(exc).__name__)
        return False


async def deep_health(settings: Settings, store: Store, vexa: VexaClient) -> dict[str, bool]:
    subscribed = False

    async def read_user() -> None:
        nonlocal subscribed
        subscribed = bool((await store.get_user("demo")).push_subscriptions)

    checks = {
        "vexa": vexa.check_bots_status(),
        "dynamodb": read_user(),
        "s3": asyncio.to_thread(_bucket, settings),
        "bedrock": asyncio.to_thread(_fast_model, settings),
    }
    results = await asyncio.gather(*(_probe(name, call) for name, call in checks.items()))
    report = dict(zip(checks, results, strict=True))
    report["dynamodb"] = report["dynamodb"] and settings.STORE == "dynamo"
    report["push_subscriptions"] = subscribed
    if (API_DIR / "app" / "scheduler.py").is_file():
        report["run_scheduler_poller"] = settings.RUN_SCHEDULER_POLLER
    return {"ok": all(report.values()), **report}
