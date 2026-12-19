"""Check the live demo from the PC. Run python -m scripts.preflight from api/."""

import re
import sys
from pathlib import Path

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import API_DIR, Settings, get_settings


def stack_urls(settings: Settings) -> dict[str, str]:
    client = boto3.Session(region_name=settings.AWS_REGION).client(
        "cloudformation",
        config=Config(connect_timeout=3, read_timeout=8, retries={"total_max_attempts": 2}),
    )
    stack = client.describe_stacks(StackName="rajai-mode")["Stacks"][0]
    return {
        output["OutputKey"]: output["OutputValue"].rstrip("/")
        for output in stack.get("Outputs", [])
        if output["OutputKey"] in {"WebUrl", "ApiUrl"}
    }


def read(client: httpx.Client, url: str, key: str = "") -> httpx.Response | None:
    try:
        return client.get(url, headers={"X-API-Key": key} if key else {})
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return None


def report(response: httpx.Response | None) -> dict[str, bool]:
    if response is None or response.status_code != 200:
        return {}
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def run(settings: Settings, client: httpx.Client) -> int:
    failed = False

    def check(label: str, passed: bool, hint: str) -> None:
        nonlocal failed
        if passed:
            print(f"PASS  {label}")
        else:
            failed = True
            print(f"FAIL  {label} - {hint}")

    try:
        urls = stack_urls(settings)
    except (BotoCoreError, ClientError, LookupError):
        urls = {}
    api = settings.API_URL.rstrip("/") or urls.get("ApiUrl", "")
    web = urls.get("WebUrl", "")
    # Never send a credential to the web distribution or to a redirect target.
    valid = bool(re.fullmatch(r"https://[a-z0-9-]+\.cloudfront\.net", api)) and api != web
    if urls.get("ApiUrl"):
        valid = valid and api == urls["ApiUrl"]
    health = report(read(client, api + "/health") if valid else None)
    check("API /health", health.get("ok") is True, "Check API_URL against ApiUrl and start EC2.")
    response = (
        read(client, api + "/health/deep", settings.API_KEY)
        if valid and settings.API_KEY.strip()
        else None
    )
    deep = report(response)
    auth_hint = "Check API_KEY and deploy the current API with update.sh."
    check("Authenticated /health/deep", bool(deep), auth_hint)
    probes = [
        ("vexa", "Vexa /bots/status", "Check Vexa containers and the server's Vexa key."),
        ("dynamodb", "DynamoDB read", "Check STORE=dynamo, the users table and instance role."),
        ("s3", "S3 HeadBucket", "Check S3_BUCKET and the instance role's ListBucket access."),
        ("bedrock", "Bedrock fast model", "Check model access, model ID and throttling."),
        (
            "push_subscriptions",
            "Push subscription saved",
            "Enable notifications in Settings on the phone.",
        ),
    ]
    if (API_DIR / "app" / "scheduler.py").is_file():
        probes.append(
            (
                "run_scheduler_poller",
                "RUN_SCHEDULER_POLLER",
                "Verify the poller is implemented and enable it on EC2.",
            )
        )
    for name, label, hint in probes:
        check(label, deep.get(name) is True, hint if deep else auth_hint)

    for path in ("/", "/sw.js"):
        result = read(client, web + path) if web else None
        hint = (
            "Check the web container and CloudFront origin."
            if web
            else "Check AWS credentials and the rajai-mode WebUrl stack output."
        )
        check("Web " + path, result is not None and result.status_code == 200, hint)
    return int(failed)


def main() -> int:
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        return run(get_settings(), client)


if __name__ == "__main__":
    raise SystemExit(main())
