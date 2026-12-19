"""Async client for the self-hosted Vexa v0.12.28 gateway.

Source references below are under vendor/vexa/core/meetings/services/meeting-api/
src/meeting_api/ unless a path starts with docs/ or core/.
"""

import re
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx

from app.config import Settings
from app.models import build_bot_name


class VexaError(Exception):
    """Safe to show on the meeting page and persist as the meeting error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise VexaError("Vexa returned an invalid response.", response.status_code)
    return body


def _validation_message(raw: dict[str, Any], payload: dict[str, Any], api_key: str) -> str:
    # bot_spawn/router.py:349-354 can echo a private invitation. Use only
    # FastAPI's human-readable messages, never the rejected input or context.
    detail = raw.get("detail", raw.get("message"))
    items = detail if isinstance(detail, list) else [detail]
    messages = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("msg") or item.get("message")
        if isinstance(item, str) and item.strip():
            messages.append(item.strip())
    message = " ".join(messages)
    url = payload["meeting_url"]
    query = parse_qs(urlsplit(url).query)
    secrets = [url, payload.get("passcode"), api_key]
    for key in ("p", "pwd", "password", "passcode"):
        secrets.extend(query.get(key, []))
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[redacted]")
    return f"Vexa rejected the request. {message}".strip()


def _room(platform: str, native_id: str) -> str:
    # bot_spawn/router.py:48-60,384-408. Teams thread IDs can include ':' and '@'.
    if platform not in ("teams", "google_meet", "zoom") or not isinstance(native_id, str):
        raise VexaError("Vexa returned an invalid meeting identity.")
    if (
        not native_id
        or len(native_id) > 255
        or native_id in {".", ".."}
        or re.search(r"[?#&=/\\\s\x00-\x1f\x7f]", native_id)
    ):
        raise VexaError("Vexa returned an invalid native meeting ID.")
    return f"{platform}/{quote(native_id, safe='')}"


class VexaClient:
    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        # docs/docs/api/meetings.mdx:259-268,306-309,351-358.
        self._http = httpx.AsyncClient(
            base_url=settings.VEXA_API_URL,
            headers={"X-API-Key": settings.VEXA_API_KEY},
            timeout=15,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> httpx.Response:
        try:
            response = await self._http.request(method, path, json=payload)
        except httpx.TimeoutException:
            raise VexaError("Vexa timed out. Check the meeting bot service.") from None
        except httpx.HTTPError:
            raise VexaError("Could not reach Vexa. Check the meeting bot service.") from None

        code = response.status_code
        if response.is_success or (method == "DELETE" and code == 404):
            return response
        if code == 401:
            raise VexaError("Vexa rejected its API key.", code)
        if method == "POST":
            # bot_spawn/router.py:482-531 and docs/docs/api/meetings.mdx:265-270.
            if code == 409:
                return response
            if code in (403, 429):
                raise VexaError(
                    "Vexa refused the bot. Check the concurrency limit or access.", code
                )
            if code == 503:
                raise VexaError(
                    "Vexa is unavailable. Check the speech-to-text configuration.", code
                )
            if code == 422 and payload:
                message = _validation_message(
                    _object(response), payload, self._http.headers["X-API-Key"]
                )
                raise VexaError(message, code)
        raise VexaError(f"Vexa request failed (HTTP {code}).", code)

    async def check_bots_status(self) -> None:
        # collector/app.py:318-345. Empty lists are valid when no bot is running.
        data = _object(await self._request("GET", "/bots/status"))
        if not isinstance(data.get("running_bots", data.get("running")), list):
            raise VexaError("Vexa returned an invalid bot status.")

    async def request_bot(
        self, meeting_url: str, passcode: str | None, bot_name: str, language: str = "en"
    ) -> tuple[str, str, dict[str, Any]]:
        if bot_name != build_bot_name(bot_name.removesuffix(" - AI notetaker")):
            raise VexaError("A Teams-safe AI notetaker name is required.")

        # bot_spawn/router.py:110-149,339-367,446-472. Supply only the URL so Vexa
        # derives both the native ID and any embedded Teams ?p= or Zoom ?pwd=.
        payload: dict[str, Any] = {
            "meeting_url": meeting_url,
            "bot_name": bot_name,
            "language": language,
            "automatic_leave": {"max_time_left_alone": 120_000},
            "transcribe_enabled": True,
            "recording_enabled": False,
        }
        if passcode:
            payload["passcode"] = passcode

        response = await self._request("POST", "/bots", payload)
        raw = _object(response)
        # bot_spawn/service.py:332-346 returns the native key on success.
        platform, native_id = raw.get("platform"), raw.get("native_meeting_id")
        if response.status_code == 409:
            # bot_spawn/adapters.py:504-506,569-571. Other 409s can refer to a
            # busy authenticated session or a stopped bot, not a reusable meeting.
            match = re.fullmatch(
                r"An active meeting already exists for ([^/]+)/([^/]+)", str(raw.get("detail"))
            )
            if match:
                platform, native_id = match.groups()
            elif not (platform and native_id):
                raise VexaError("Vexa could not identify a reusable meeting bot.", 409)
        _room(platform, native_id)
        return platform, native_id, raw

    async def _transcript(self, platform: str, native_meeting_id: str) -> dict[str, Any]:
        # collector/app.py:209-240 and collector/adapters.py:454-494. An empty
        # transcript returns segments=[], whereas 404 means an unknown/deleted room.
        room = _room(platform, native_meeting_id)
        return _object(await self._request("GET", f"/transcripts/{room}"))

    async def get_transcript(self, platform: str, native_meeting_id: str) -> list[dict[str, Any]]:
        segments, _ = await self.get_transcript_snapshot(platform, native_meeting_id)
        return segments

    async def get_transcript_snapshot(
        self, platform: str, native_meeting_id: str
    ) -> tuple[list[dict[str, Any]], str | None]:
        body = await self._transcript(platform, native_meeting_id)
        segments = body.get("segments")
        if not isinstance(segments, list) or not all(isinstance(s, dict) for s in segments):
            raise VexaError("Vexa returned an invalid transcript.")
        status = body.get("status")
        return segments, status if isinstance(status, str) else None

    async def get_meeting_status(self, platform: str, native_meeting_id: str) -> str:
        # docs/docs/api/meetings.mdx:69-77,339-341. Unlike /bots/status
        # (collector/app.py:318-345), the transcript retains completed and failed.
        status = (await self._transcript(platform, native_meeting_id)).get("status")
        if not isinstance(status, str) or not status.strip():
            raise VexaError("Vexa returned no meeting status.")
        return status

    async def stop_bot(self, platform: str, native_meeting_id: str) -> None:
        # lifecycle/stop_router.py:106-145. An already stopped bot also returns 404.
        room = _room(platform, native_meeting_id)
        await self._request("DELETE", f"/bots/{room}")
