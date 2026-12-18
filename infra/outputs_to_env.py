"""Print Rajai Mode CloudFormation outputs as backend environment settings."""

import argparse

import boto3
from botocore.exceptions import BotoCoreError, ClientError

OUTPUT_TO_ENV = {
    "MeetingsTableName": "TABLE_MEETINGS",
    "TranscriptTableName": "TABLE_TRANSCRIPT",
    "AlertsTableName": "TABLE_ALERTS",
    "UsersTableName": "TABLE_USERS",
    "BucketName": "S3_BUCKET",
    "QueueUrl": "SCHEDULER_QUEUE_URL",
    "QueueArn": "SCHEDULER_QUEUE_ARN",
    "SchedulerRoleArn": "SCHEDULER_ROLE_ARN",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stack_name", nargs="?", default="rajai-mode")
    args = parser.parse_args()

    try:
        client = boto3.client("cloudformation", region_name="ap-southeast-2")
        stack = client.describe_stacks(StackName=args.stack_name)["Stacks"][0]
    except (BotoCoreError, ClientError) as exc:
        raise SystemExit(str(exc)) from exc

    outputs = {item["OutputKey"]: item["OutputValue"] for item in stack.get("Outputs", [])}
    missing = [name for name in OUTPUT_TO_ENV if not outputs.get(name)]
    if missing:
        raise SystemExit(f"Missing stack outputs for {args.stack_name}: {', '.join(missing)}")

    for name, variable in OUTPUT_TO_ENV.items():
        print(f"{variable}={outputs[name]}")


if __name__ == "__main__":
    main()
