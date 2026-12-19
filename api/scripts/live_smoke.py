"""Start a Teams meeting with the practice rules. Press Ctrl+C to stop the bot."""

import argparse
import getpass
import json
import sys
import warnings
from collections.abc import Callable
from time import sleep
from urllib.parse import unquote, unquote_plus, urlsplit

import httpx

from app.config import get_settings
from app.schemas import https_host

PAGE_SIZE = 500


def _printer(link: str, api_key: str) -> Callable[[str], None]:
    # An invitation can appear inside a speaker name, transcript or alert.
    secrets = {link, api_key}
    for part in urlsplit(link).query.split("&"):
        name, _, value = part.partition("=")
        if value and unquote(name).lower() in {"p", "passcode", "pwd"}:
            secrets.update((value, unquote(value), unquote_plus(value)))
    hidden = sorted(secrets, key=len, reverse=True)

    def show(message: str) -> None:
        for secret in hidden:
            message = message.replace(secret, "[redacted]")
        print(message, flush=True)

    return show


def _watch(client: httpx.Client, path: str, show: Callable[[str], None]) -> int:
    after_seq = -1
    seen: set[str] = set()
    while True:
        meeting = client.get(path).raise_for_status().json()
        status = meeting["status"]
        show(f"status={status} vexa_status={meeting.get('vexa_status') or '-'}")
        while True:
            params = {"after_seq": after_seq, "limit": PAGE_SIZE}
            lines = client.get(f"{path}/transcript", params=params).raise_for_status().json()
            previous = after_seq
            for line in lines:
                if line["seq"] > after_seq:
                    show(f"[{line['start_s']:.1f}s] {line['speaker']}: {line['text']}")
                    after_seq = line["seq"]
            if len(lines) < PAGE_SIZE or previous == after_seq:
                break
        for alert in client.get(f"{path}/alerts").raise_for_status().json():
            if alert["alert_id"] not in seen:
                show(f"[{alert['at_s']:.1f}s] Alert {alert['level']} | {alert['reason']}")
                seen.add(alert["alert_id"])
        if status in {"ended", "failed", "cancelled"}:
            return 0 if status == "ended" else 1
        sleep(5)


def _stop(client: httpx.Client, path: str) -> None:
    try:
        client.post(f"{path}/stop").raise_for_status()
        print("Bot stop requested.")
    except httpx.HTTPError:
        print("Could not confirm the stop. Check Teams for the bot.", file=sys.stderr)


def _run(client: httpx.Client, payload: dict[str, object], show: Callable[[str], None]) -> int:
    created = client.post("/meetings", json=payload).raise_for_status().json()
    path = f"/meetings/{created['meeting_id']}"
    started = False
    try:
        client.post(f"{path}/start").raise_for_status()
        started = True
        return _watch(client, path, show)
    except KeyboardInterrupt:
        _stop(client, path)
        return 130
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
        # The server can have accepted /start even if its response timed out.
        if started or isinstance(exc, httpx.RequestError):
            _stop(client, path)
        raise


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("link", nargs="?", help="Teams meeting link. Omit for hidden input.")
    parser.add_argument("--api-url", help="Override API_URL.")
    parser.add_argument("--api-key", help="Override API_KEY. Prefer api/.env to keep it private.")
    args, extra = parser.parse_known_args(argv)
    if extra:
        parser.error("Unexpected arguments. Quote the meeting link or omit it for hidden input.")

    try:
        settings = get_settings()
        api_url = httpx.URL(args.api_url or settings.API_URL)
        api_key = args.api_key or settings.API_KEY
        if not api_key.strip() or not api_url.host:
            parser.error("Set API_URL and API_KEY in api/.env or pass both as arguments.")
        if api_url.scheme != "https" and not (
            api_url.scheme == "http" and api_url.host in {"127.0.0.1", "localhost", "::1"}
        ):
            parser.error("Use HTTPS for API_URL outside localhost.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            link = (args.link or getpass.getpass("Teams meeting link (hidden): ")).strip()
        if https_host(link) not in {
            "teams.live.com",
            "teams.microsoft.com",
            "teams.cloud.microsoft",
        }:
            parser.error("Supply a Teams meeting link.")

        practice = json.loads((settings.FIXTURES_DIR / "practice.config.json").read_text("utf-8"))
        payload = {key: practice[key] for key in ("display_name", "nicknames", "rules")}
        payload.update(meeting_url=link, source_kind="live")
        show = _printer(link, api_key)
        with httpx.Client(
            base_url=api_url, headers={"X-API-Key": api_key}, transport=transport, timeout=45
        ) as client:
            return _run(client, payload, show)
    except KeyboardInterrupt:
        return 130
    except httpx.HTTPStatusError as exc:
        print(f"Rajai returned HTTP {exc.response.status_code}.", file=sys.stderr)
    except httpx.HTTPError:
        print("Could not reach Rajai. Check the API connection and bot status.", file=sys.stderr)
    except (getpass.GetPassWarning, EOFError):
        print("Run in a private interactive terminal to enter the Teams link.", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, httpx.InvalidURL):
        # HTTP errors and validation exceptions can contain the full private invitation.
        print("Check your settings, Teams link, practice config and API response.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
