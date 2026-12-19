from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from botocore.exceptions import ClientError

from infra import deploy_api

RESOURCES = {
    "S3_BUCKET": "media",
    "TABLE_MEETINGS": "meetings",
    "TABLE_TRANSCRIPT": "transcript",
    "TABLE_ALERTS": "alerts",
    "TABLE_USERS": "users",
}
OUTPUTS = {
    "BucketName": "media",
    "MeetingsTableName": "meetings",
    "TranscriptTableName": "transcript",
    "AlertsTableName": "alerts",
    "UsersTableName": "users",
}


def test_build_private_env(tmp_path: Path) -> None:
    local = tmp_path / ".env"
    settings = {
        **RESOURCES,
        "STORE": "memory",
        "API_KEY": "test-$literal",
        "RUN_SCHEDULER_POLLER": "true",
        "FIXTURES_DIR": "../fixtures",
        "VEXA_API_KEY": "local-only",
        "AWS_ACCESS_KEY_ID": "local-only",
        "AWS_SECRET_ACCESS_KEY": "local-only",
        "AWS_SESSION_TOKEN": "local-only",
        "AWS_PROFILE": "local-only",
        "API_URL": "local-only",
        "UNRELATED": "local-only",
    }
    original = "".join(f"{k}={v}\n" for k, v in settings.items())
    local.write_text(original)
    result = deploy_api.server_env(local, OUTPUTS).decode()
    assert "local-only" not in result and result.endswith("\n")
    assert dict(line.split("=", 1) for line in result.splitlines()) == {
        **RESOURCES,
        **deploy_api.OVERRIDES,
        "API_KEY": "test-$literal",
    }
    assert local.read_text() == original
    local.write_text(original.replace("test-$literal", ""))
    with pytest.raises(SystemExit, match="API_KEY"):
        deploy_api.server_env(local, OUTPUTS)


@pytest.mark.parametrize("failed_at", ["upload", "install", None])
def test_cleanup_and_ssm_privacy(
    failed_at: str | None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(deploy_api.time, "sleep", lambda seconds: None)
    ssm, s3 = Mock(), Mock()
    ssm.send_command.return_value = {"Command": {"CommandId": "example"}}
    ssm.get_command_invocation.return_value = {
        "Status": "Failed" if failed_at == "install" else "Success",
        "StandardOutputContent": "private output",
    }
    s3.generate_presigned_url.return_value = "https://example.test/private-url"
    s3.head_object.side_effect = ClientError(
        {"ResponseMetadata": {"HTTPStatusCode": 404}, "Error": {"Code": "404"}}, "HeadObject"
    )
    put = Mock(return_value=httpx.Response(403 if failed_at == "upload" else 200))
    monkeypatch.setattr(deploy_api.httpx, "put", put)
    if failed_at:
        with pytest.raises(SystemExit, match="failed"):
            deploy_api.transfer(ssm, s3, "instance", "media", b"private settings")
    else:
        deploy_api.transfer(ssm, s3, "instance", "media", b"private settings")
    args = s3.generate_presigned_url.call_args.kwargs
    assert args["ExpiresIn"] == 300
    assert put.call_args.kwargs["content"] == b"private settings"
    assert ssm.send_command.call_count == (0 if failed_at == "upload" else 1)
    assert "private" not in str(
        ssm.send_command.call_args.kwargs["Parameters"] if ssm.send_command.called else {}
    )
    captured = capsys.readouterr()
    assert "private-url" not in captured.out + captured.err
    assert "private output" not in captured.out + captured.err
    obj = {"Bucket": "media", "Key": args["Params"]["Key"]}
    s3.delete_object.assert_called_once_with(**obj)
    s3.head_object.assert_called_once_with(**obj)
