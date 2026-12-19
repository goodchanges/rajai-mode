from pathlib import Path

import httpx
import pytest
from botocore.exceptions import NoCredentialsError

from app.config import Settings
from scripts import preflight


@pytest.mark.parametrize(
    "failed",
    [
        "",
        "api",
        "auth",
        "vexa",
        "s3",
        "bedrock",
        "dynamodb",
        "push_subscriptions",
        "run_scheduler_poller",
        "/",
        "/sw.js",
        "offline",
    ],
)
def test_preflight(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    failed: str,
) -> None:
    # Pretend scheduling is built, so the poller check is covered too.
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "scheduler.py").write_text("")
    monkeypatch.setattr(preflight, "API_DIR", tmp_path)
    api = "https://api.cloudfront.net"
    web = "https://web.cloudfront.net"
    settings = Settings(_env_file=None, API_URL=api + "/", API_KEY="private-key")
    monkeypatch.setattr(preflight, "stack_urls", lambda _: {"ApiUrl": api, "WebUrl": web})
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append(path)
        if path == "/health/deep":
            assert request.url.host == "api.cloudfront.net"
            assert request.headers["X-API-Key"] == "private-key"
            if failed == "auth":
                return httpx.Response(401)
            if failed == "offline":
                raise httpx.ReadTimeout("private-key")
            checks = [
                "vexa",
                "s3",
                "bedrock",
                "dynamodb",
                "push_subscriptions",
                "run_scheduler_poller",
            ]
            return httpx.Response(200, json={key: key != failed for key in checks})
        assert "X-API-Key" not in request.headers
        if path == "/health":
            return httpx.Response(200, json={"ok": failed != "api"})
        assert request.url.host == "web.cloudfront.net"
        return httpx.Response(500 if failed == path else 200)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert preflight.run(settings, client) == int(bool(failed))
    assert seen == ["/health", "/health/deep", "/", "/sw.js"]
    output = capsys.readouterr().out
    assert "private-key" not in output
    assert ("FAIL" in output) == bool(failed)
    assert all(" - " in line for line in output.splitlines() if line.startswith("FAIL"))


def test_preflight_without_scheduler_or_stack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(preflight, "API_DIR", tmp_path)

    def unavailable(_: Settings) -> dict[str, str]:
        raise NoCredentialsError()

    monkeypatch.setattr(preflight, "stack_urls", unavailable)
    settings = Settings(_env_file=None, API_URL="", API_KEY="")
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: pytest.fail("Unexpected request"))
    ) as client:
        assert preflight.run(settings, client) == 1
    output = capsys.readouterr().out
    assert "RUN_SCHEDULER_POLLER" not in output
    assert "FAIL  Web /sw.js" in output
