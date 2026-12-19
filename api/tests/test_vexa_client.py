import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest

from app.config import Settings
from app.vexa_client import VexaClient, VexaError

URL = "https://teams.live.com/meet/1234567890123?p=link-code"
BOT = "Ayush - AI notetaker"
ROOM = {"platform": "teams", "native_meeting_id": "1234567890123"}


@asynccontextmanager
async def mock_vexa(
    *replies: httpx.Response | httpx.HTTPError,
) -> AsyncIterator[tuple[VexaClient, list[httpx.Request]]]:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "vexa.test"
        assert request.headers["X-API-Key"] == "test-key"
        assert set(request.extensions["timeout"].values()) == {15}
        reply = replies[len(requests)]
        requests.append(request)
        if isinstance(reply, httpx.HTTPError):
            raise reply
        return reply

    settings = Settings(_env_file=None, VEXA_API_URL="http://vexa.test", VEXA_API_KEY="test-key")
    client = VexaClient(settings, transport=httpx.MockTransport(respond))
    try:
        yield client, requests
    finally:
        await client.aclose()


@pytest.mark.parametrize("passcode", [None, "", "separate-code"])
async def test_request_bot_uses_url_and_server_name(passcode: str | None) -> None:
    raw = {**ROOM, "id": 7, "status": "requested"}
    async with mock_vexa(httpx.Response(201, json=raw)) as (client, requests):
        assert await client.request_bot(URL, passcode, BOT) == ("teams", "1234567890123", raw)
    [request] = requests
    assert (request.method, request.url.path) == ("POST", "/bots")
    assert json.loads(request.content) == {
        "meeting_url": URL,
        "bot_name": BOT,
        "language": "en",
        "automatic_leave": {"max_time_left_alone": 120_000},
        "transcribe_enabled": True,
        "recording_enabled": False,
        **({"passcode": passcode} if passcode else {}),
    }


@pytest.mark.parametrize("name", ["Ayush", "Ayush (AI notetaker)", "Ayush! - AI notetaker"])
async def test_invalid_name_never_leaves_server(name: str) -> None:
    async with mock_vexa() as (client, calls):
        with pytest.raises(VexaError, match="notetaker"):
            await client.request_bot(URL, None, name)
        assert not calls


async def test_duplicate_reuses_native_key_from_vexa_conflict() -> None:
    raw = {"detail": "An active meeting already exists for teams/1234567890123"}
    async with mock_vexa(httpx.Response(409, json=raw)) as (client, calls):
        assert await client.request_bot(URL, None, BOT, "hi") == ("teams", "1234567890123", raw)
        assert len(calls) == 1
        assert json.loads(calls[0].content)["language"] == "hi"


@pytest.mark.parametrize(
    ("code", "detail", "message"),
    [
        (403, "limit reached", "concurrency"),
        (429, "limit reached", "concurrency"),
        (503, "no transcription backend configured", "speech-to-text"),
        (409, "Terminal meeting is no longer reusable", "reusable"),
        (422, f"unrecognized meeting link {URL} test-key separate-code", "unrecognized meeting"),
    ],
)
async def test_spawn_errors_are_safe_to_show(code: int, detail: str, message: str) -> None:
    async with mock_vexa(httpx.Response(code, json={"detail": detail})) as (client, _):
        with pytest.raises(VexaError, match=message) as error:
            await client.request_bot(URL, "separate-code", BOT)
        assert error.value.status_code == code
        for secret in ("link-code", "test-key", "separate-code"):
            assert secret not in str(error.value)


@pytest.mark.parametrize(
    "detail",
    [
        [{"msg": "Invalid link", "input": "private input"}, {"msg": "Retry without link-code"}],
        {"message": "Invalid link", "input": "private input"},
    ],
)
async def test_structured_validation_omits_rejected_input(detail: object) -> None:
    async with mock_vexa(httpx.Response(422, json={"detail": detail})) as (client, _):
        with pytest.raises(VexaError, match="Invalid link") as error:
            await client.request_bot(URL, None, BOT)
    assert "private input" not in str(error.value)
    assert "link-code" not in str(error.value)


async def test_native_id_cannot_escape_its_path_segment() -> None:
    async with mock_vexa() as (client, calls):
        with pytest.raises(VexaError, match="native meeting ID"):
            await client.stop_bot("teams", "../other-room")
        assert not calls


async def test_transcript_and_terminal_status_use_native_key() -> None:
    native_id = "19:meeting_abc@thread.v2"
    segments = [{"text": "draft", "completed": False}, {"text": "done", "completed": True}]
    states = ["awaiting_admission", "active", "completed", "failed"]
    responses = [httpx.Response(200, json={"segments": segments, "status": s}) for s in states]
    async with mock_vexa(httpx.Response(200, json={"segments": segments}), *responses) as (
        client,
        calls,
    ):
        assert await client.get_transcript("teams", native_id) == segments
        for status in states:
            assert await client.get_meeting_status("teams", native_id) == status
    for request in calls:
        assert request.method == "GET"
        assert request.url.raw_path == b"/transcripts/teams/19%3Ameeting_abc%40thread.v2"


async def test_empty_transcript_differs_from_missing_room_and_bad_payload() -> None:
    async with mock_vexa(
        httpx.Response(200, json={"segments": []}),
        httpx.Response(404, json={"detail": "Meeting not found"}),
        httpx.Response(200, json={}),
        httpx.Response(200, content=b"not json"),
    ) as (client, _):
        assert await client.get_transcript("teams", "1234567890123") == []
        with pytest.raises(VexaError) as error:
            await client.get_transcript("teams", "1234567890123")
        assert error.value.status_code == 404
        with pytest.raises(VexaError, match="transcript"):
            await client.get_transcript("teams", "1234567890123")
        with pytest.raises(VexaError, match="invalid response"):
            await client.get_meeting_status("teams", "1234567890123")


async def test_stop_is_idempotent_and_does_not_hide_service_errors() -> None:
    async with mock_vexa(
        httpx.Response(200, json={"status": "stopping"}),
        httpx.Response(404),
        httpx.Response(503),
    ) as (client, calls):
        await client.stop_bot("teams", "1234567890123")
        await client.stop_bot("teams", "1234567890123")
        with pytest.raises(VexaError, match="503"):
            await client.stop_bot("teams", "1234567890123")
    for request in calls:
        assert (request.method, request.url.path) == ("DELETE", "/bots/teams/1234567890123")


async def test_transport_errors_do_not_expose_request_details() -> None:
    async with mock_vexa(httpx.ReadTimeout(URL), httpx.ConnectError(URL)) as (client, _):
        for message in ("timed out", "reach Vexa"):
            with pytest.raises(VexaError, match=message) as error:
                await client.request_bot(URL, None, BOT)
            assert URL not in str(error.value)
