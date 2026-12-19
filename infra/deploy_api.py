"""Deploy the checked-out Rajai API revision through SSM from the developer PC."""

import argparse
import base64
import hashlib
import logging
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
REGION = "ap-southeast-2"
STACK = "rajai-mode"
OVERRIDES = {
    "AWS_REGION": REGION,
    "STORE": "dynamo",
    "RUN_SCHEDULER_POLLER": "false",
    "VEXA_API_URL": "http://127.0.0.1:18056",
    "FIXTURES_DIR": "/app/fixtures",
    "WEB_BASE_URL": "http://localhost:3000",
}


def server_env(local: Path, outputs: dict[str, str]) -> bytes:
    """Build Compose raw-format settings in memory, without importing laptop credentials."""
    allowed = dotenv_values(ROOT / "api/.env.example", interpolate=False)
    values = {
        key: value
        for key, value in dotenv_values(local, interpolate=False, encoding="utf-8-sig").items()
        if key in allowed
        and not key.startswith("AWS_")
        and key not in {"VEXA_API_KEY", "API_URL"}
        and value is not None
    }
    values.update(OVERRIDES)
    if not values.get("API_KEY", "").strip():
        raise SystemExit("Set a nonempty API_KEY in api/.env before deployment.")
    for name, output in {
        "S3_BUCKET": "BucketName",
        "TABLE_MEETINGS": "MeetingsTableName",
        "TABLE_TRANSCRIPT": "TranscriptTableName",
        "TABLE_ALERTS": "AlertsTableName",
        "TABLE_USERS": "UsersTableName",
    }.items():
        if values.get(name) != outputs[output]:
            raise SystemExit(f"Check {name} against the Sydney stack.")
    if any(any(c in value for c in "\r\n\0") for value in values.values()):
        raise SystemExit("Compose raw settings must each occupy one line.")
    return "".join(f"{key}={value}\n" for key, value in values.items()).encode()


def remote(ssm: Any, instance: str, label: str, command: str, timeout: int = 180) -> None:
    """Keep both signed URLs and all config values outside Run Command history."""
    print(label, flush=True)
    response = ssm.send_command(
        InstanceIds=[instance],
        DocumentName="AWS-RunShellScript",
        Comment=label,
        TimeoutSeconds=60,
        Parameters={"commands": ["set -eu", command], "executionTimeout": [str(timeout)]},
    )
    command_id = response["Command"]["CommandId"]
    deadline = time.monotonic() + timeout + 75
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            result = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        status = result["Status"]
        if status == "Success":
            return
        if status not in {"Pending", "InProgress", "Delayed"}:
            raise SystemExit(f"{label} failed ({status}, SSM {command_id}).")
    raise SystemExit(f"Check timed-out SSM command {command_id} before retrying.")


def transfer(ssm: Any, s3: Any, instance: str, bucket: str, body: bytes) -> None:
    key = f"deploy/api-{uuid4().hex}"
    obj = {"Bucket": bucket, "Key": key}
    checksum = base64.b64encode(hashlib.sha256(body).digest()).decode()
    put = s3.generate_presigned_url(
        "put_object", Params={**obj, "ChecksumSHA256": checksum}, ExpiresIn=300
    )
    try:
        response = httpx.put(
            put, content=body, headers={"x-amz-checksum-sha256": checksum}, timeout=30
        )
        if not response.is_success:
            raise SystemExit(f"Config upload failed (HTTP {response.status_code}).")
        # The host signs its GET with the instance role and pipes it to curl.
        remote(
            ssm,
            instance,
            "Install private API settings",
            f"bash /opt/rajai/deploy/ec2/install-api-env.sh {shlex.quote(bucket)} {key} >/dev/null 2>&1",
        )
    finally:
        s3.delete_object(**obj)
        try:
            s3.head_object(**obj)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
        else:
            raise SystemExit("Temporary config object still exists. Check S3 immediately.")
        print("Temporary S3 object removed.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Read-only configuration check")
    args = parser.parse_args()
    session = boto3.Session(region_name=REGION)
    stack = session.client("cloudformation").describe_stacks(StackName=STACK)["Stacks"][0]
    outputs = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    instance = outputs["InstanceId"]
    body = server_env(ROOT / "api/.env", outputs)
    print("Local API settings match the Sydney stack.", flush=True)
    if args.check:
        return

    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    ssm = session.client("ssm")
    for _ in range(60):
        nodes = ssm.describe_instance_information(
            Filters=[{"Key": "InstanceIds", "Values": [instance]}]
        )["InstanceInformationList"]
        if nodes and nodes[0]["PingStatus"] == "Online":
            break
        time.sleep(5)
    else:
        raise SystemExit("EC2 did not come online in Systems Manager.")

    remote(
        ssm,
        instance,
        "Pull the pushed revision and build the API",
        "cd /opt/rajai\ngit pull --ff-only --quiet\n"
        f'test "$(git rev-parse HEAD)" = {shlex.quote(rev)}\n'
        "docker build -q -t rajai-api:local api",
        timeout=900,
    )
    s3 = session.client("s3", config=Config(signature_version="s3v4"))
    transfer(ssm, s3, instance, outputs["BucketName"], body)
    remote(
        ssm,
        instance,
        "Start the API and check its health",
        "bash /opt/rajai/deploy/ec2/update.sh",
        timeout=600,
    )
    print("API healthy on EC2. Check CloudFront from the PC.")


if __name__ == "__main__":
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        main()
    except ClientError as exc:
        raise SystemExit(
            f"AWS {exc.operation_name} failed ({exc.response['Error']['Code']})."
        ) from None
    except (BotoCoreError, httpx.HTTPError, httpx.InvalidURL, OSError, ValueError) as exc:
        # HTTP exceptions can include signed URLs. Never print their text or tracebacks.
        raise SystemExit(f"Deployment failed ({type(exc).__name__}).") from None
