import json
from unittest.mock import Mock

import httpx
import pytest

from app.config import API_DIR, Settings
from scripts import live_smoke

LINK = "https://teams.live.com/meet/1234567890123?p=test%2Bpasscode"
KEY = "private-test-key"


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("API_URL", "https://rajai.test")
    monkeypatch.setenv("API_KEY", KEY)
    config = Settings(_env_file=None, FIXTURES_DIR=API_DIR.parent / "fixtures")
    monkeypatch.setattr(live_smoke, "get_settings", lambda: config)
    return config


def assert_private(output: str) -> None:
    for private in (LINK, KEY, "test+passcode", "test%2Bpasscode"):
        assert private not in output


def test_smoke_prints_only_new_lines_and_alerts_through_last_page(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    practice = json.loads((settings.FIXTURES_DIR / "practice.config.json").read_text("utf-8"))
    assert len(practice["rules"]) == 4
    sleep = Mock()
    monkeypatch.setattr(live_smoke, "sleep", sleep)
    monkeypatch.setattr(live_smoke, "PAGE_SIZE", 2)
    first = {"seq": 0, "start_s": 0, "speaker": "Sam", "text": f"Opening {LINK}"}
    second = {"seq": 1, "start_s": 2, "speaker": "Lee", "text": f"Budget {KEY}"}
    last = {"seq": 2, "start_s": 4, "speaker": "Lee", "text": "Last words"}
    a = {"alert_id": "a", "at_s": 1, "level": "call", "reason": "Update test+passcode"}
    b = {"alert_id": "b", "at_s": 5, "level": "notify", "reason": "Client test%2Bpasscode"}
    replies = [
        ("POST", "/meetings", {"meeting_id": "m", "meeting_url": LINK}),
        ("POST", "/meetings/m/start", {"status": "joining"}),
        ("GET", "/meetings/m", {"status": "live", "vexa_status": "active"}),
        ("GET", "/meetings/m/transcript?after_seq=-1&limit=2", [first]),
        ("GET", "/meetings/m/alerts", [a]),
        ("GET", "/meetings/m", {"status": "ended", "vexa_status": "completed"}),
        ("GET", "/meetings/m/transcript?after_seq=0&limit=2", [first, second]),
        ("GET", "/meetings/m/transcript?after_seq=1&limit=2", [last]),
        ("GET", "/meetings/m/alerts", [b, a]),
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        method, path, data = replies.pop(0)
        assert request.method == method and str(request.url) == f"https://rajai.test{path}"
        assert request.headers["X-API-Key"] == KEY
        if path == "/meetings":
            assert json.loads(request.content) == {
                **practice,
                "meeting_url": LINK,
                "source_kind": "live",
            }
        return httpx.Response(200, json=data)

    assert live_smoke.main([LINK], transport=httpx.MockTransport(respond)) == 0
    assert not replies
    sleep.assert_called_once_with(5)
    out, err = capsys.readouterr()
    assert "status=live vexa_status=active" in out
    assert "status=ended vexa_status=completed" in out
    for phrase in ("Opening", "Budget", "Last words", "Update", "Client"):
        assert out.count(phrase) == 1
    assert_private(out + err)


def test_hidden_invitation_and_ctrl_c_stop(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompt = Mock(return_value=LINK)
    monkeypatch.setattr(live_smoke.getpass, "getpass", prompt)
    monkeypatch.setattr(live_smoke, "sleep", Mock(side_effect=KeyboardInterrupt))
    calls: list[tuple[str, str]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "override-key"
        assert request.url.host == "override.test"
        calls.append((request.method, request.url.path))
        if request.url.path == "/meetings":
            assert json.loads(request.content)["meeting_url"] == LINK
            return httpx.Response(201, json={"meeting_id": "m"})
        if request.url.path.endswith(("/transcript", "/alerts")):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"status": "joining", "vexa_status": "awaiting_admission"})

    args = ["--api-url", "https://override.test/", "--api-key", "override-key"]
    assert live_smoke.main(args, transport=httpx.MockTransport(respond)) == 130
    prompt.assert_called_once()
    assert calls[-1] == ("POST", "/meetings/m/stop")
    assert calls.count(calls[-1]) == 1
    out, err = capsys.readouterr()
    assert "awaiting_admission" in out and "override-key" not in out + err
    assert_private(out + err)


def test_http_failure_does_not_echo_response(capsys: pytest.CaptureFixture[str]) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": f"{LINK} {KEY}"})

    assert live_smoke.main([LINK], transport=httpx.MockTransport(respond)) == 1
    out, err = capsys.readouterr()
    assert "HTTP 422" in err
    assert_private(out + err)


@pytest.mark.parametrize("timeout_at", ["/meetings/m/start", "/meetings/m"])
def test_timeout_requests_cleanup_without_exposing_secrets(
    timeout_at: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == timeout_at:
            raise httpx.ReadTimeout(f"{LINK} {KEY}")
        if request.url.path.endswith("/stop"):
            return httpx.Response(502, json={"detail": LINK})
        return httpx.Response(200, json={"meeting_id": "m"})

    assert live_smoke.main([LINK], transport=httpx.MockTransport(respond)) == 1
    assert calls[-2:] == [timeout_at, "/meetings/m/stop"]
    out, err = capsys.readouterr()
    assert "Could not confirm the stop" in err
    assert_private(out + err)
