import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from datetime import timedelta
from pathlib import Path
from secrets import compare_digest
from typing import Annotated
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import JsonValue

from app import selfies
from app.alerts import polly
from app.alerts.dispatcher import AlertDispatcher
from app.config import get_settings
from app.engine.ai_check import AiChecker
from app.engine.runner import MeetingRunner, get_runner, live_runner_active, stop_all_runners
from app.health import deep_health
from app.models import Alert, Meeting, Rule, TranscriptLine, User, utc_now
from app.schemas import (
    AlertDetail,
    DashboardMeeting,
    FeedbackInput,
    MeetingDetail,
    MeetingInput,
    PushEndpoint,
    PushSubscription,
    SelfieInput,
    SelfieUpload,
)
from app.sources.base import TranscriptSource
from app.sources.transcript_file import TranscriptFileSource
from app.sources.vexa_live import VexaLiveSource
from app.store import Store, get_store
from app.summary import Summary, summarize_saved, summary_failure
from app.vexa_client import VexaClient, VexaError

logger = logging.getLogger(f"uvicorn.{__name__}")

StoreDep = Annotated[Store, Depends(get_store)]


async def require_meeting(meeting_id: str, store: StoreDep) -> Meeting:
    meeting = await store.get_meeting(meeting_id)
    if meeting is None or meeting.user_id != "demo":
        raise HTTPException(status_code=404, detail="Meeting not found")
    return meeting


MeetingDep = Annotated[Meeting, Depends(require_meeting)]


def replay_path(directory: Path, name: str | None) -> Path:
    if not name or not re.fullmatch(r"[\w.-]+", name, re.ASCII) or name in {".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid or missing replay name")
    path = (directory / f"{name}.transcript.json").resolve()
    if path.parent != directory or not path.is_file():
        raise HTTPException(status_code=404, detail="Transcript fixture not found")
    return path


async def fail_interrupted_meetings(store: Store) -> None:
    now = utc_now()
    cutoff = now - timedelta(minutes=2)
    for candidate in await store.list_meetings("demo"):
        if candidate.status not in {"joining", "live"}:
            continue
        # The dashboard index can lag a completed write. Re-read the base row.
        meeting = await store.get_meeting(candidate.meeting_id)
        if not meeting or meeting.user_id != "demo" or meeting.status not in {"joining", "live"}:
            continue
        since = meeting.status_since or meeting.joined_at or meeting.created_at
        if since < cutoff and get_runner(meeting.meeting_id) is None:
            await store.update_meeting(
                meeting.meeting_id, status="failed", ended_at=now, error="The server restarted."
            )
            logger.warning(
                "Meeting %s status=%s -> failed after server restart",
                meeting.meeting_id,
                meeting.status,
            )


def create_app(*, vexa_client: VexaClient | None = None) -> FastAPI:
    settings = get_settings()
    vexa = vexa_client or VexaClient(settings)
    live_lock = asyncio.Lock()
    # Serialize read-modify-write operations for the single demo user.
    user_lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not settings.API_KEY:
            logger.warning("API_KEY is empty. API authentication is disabled.")
        async with aclosing(vexa):
            store_factory = app.dependency_overrides.get(get_store, get_store)
            try:
                async with asyncio.timeout(15):
                    await fail_interrupted_meetings(store_factory())
            except (BotoCoreError, ClientError, TimeoutError) as exc:
                # Leave the diagnostics available during a DynamoDB outage.
                logger.error("Startup meeting recovery incomplete (%s)", type(exc).__name__)
            try:
                yield
            finally:
                await stop_all_runners()

    async def require_api_key(
        request: Request,
        key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    ) -> None:
        endpoint = request.scope["endpoint"]
        if endpoint in (health, public_config) or (
            not settings.API_KEY and endpoint is not health_deep
        ):
            return
        if (
            not settings.API_KEY
            or key is None
            or not compare_digest(key.encode(), settings.API_KEY.encode())
        ):
            raise HTTPException(status_code=401, detail="Missing or invalid API key")

    app = FastAPI(
        title="Rajai Mode",
        lifespan=lifespan,
        dependencies=[Depends(require_api_key)],
        # FastAPI's built-in docs bypass route dependencies. Only enable them locally.
        openapi_url=None if settings.API_KEY else "/openapi.json",
    )

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/health/deep")
    async def health_deep(store: StoreDep, response: Response) -> dict[str, bool]:
        response.headers["Cache-Control"] = "no-store"
        return await deep_health(settings, store, vexa)

    @app.get("/public-config")
    async def public_config() -> dict[str, str]:
        return {"vapid_public_key": settings.VAPID_PUBLIC_KEY}

    @app.post("/uploads/selfie")
    async def upload_selfie(body: SelfieInput, response: Response) -> SelfieUpload:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await asyncio.to_thread(selfies.create_upload, settings, body)
        except selfies.SIGNING_ERRORS as exc:
            logger.warning("Could not prepare photo upload (%s)", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Photo upload is unavailable") from None

    @app.post("/meetings", status_code=201)
    async def create_meeting(body: MeetingInput, store: StoreDep) -> Meeting:
        rules = [Rule(id=uuid4().hex, text=rule.text, level=rule.level) for rule in body.rules]
        meeting = Meeting(
            meeting_id=uuid4().hex,
            rules=rules,
            **body.model_dump(exclude={"rules"}),
        )
        saved = await store.create_meeting(meeting)
        logger.info("Meeting %s status=%s", saved.meeting_id, saved.status)
        return saved

    @app.get("/meetings")
    async def list_meetings(store: StoreDep, response: Response) -> list[DashboardMeeting]:
        response.headers["Cache-Control"] = "no-store"

        async def item(meeting: Meeting) -> DashboardMeeting:
            return DashboardMeeting(
                **meeting.model_dump(),
                alert_count=await store.count_alerts(meeting.meeting_id),
                selfie_url=await selfies.photo_url(settings, meeting.selfie_key),
            )

        meetings = await store.list_meetings("demo")
        return await asyncio.gather(*(item(meeting) for meeting in meetings))

    @app.get("/meetings/{meeting_id}")
    async def get_meeting(meeting: MeetingDep, response: Response) -> MeetingDetail:
        response.headers["Cache-Control"] = "no-store"
        return MeetingDetail(
            **meeting.model_dump(), selfie_url=await selfies.photo_url(settings, meeting.selfie_key)
        )

    def launch(meeting: Meeting, source: TranscriptSource, store: Store) -> MeetingRunner:
        runner = MeetingRunner(
            meeting,
            source,
            store,
            AiChecker(settings=settings),
            AlertDispatcher(store, settings, user_lock),
            settings,
        )
        if not runner.start():
            raise HTTPException(status_code=409, detail="Meeting is already running")
        return runner

    async def start_live(requested: Meeting, store: Store) -> dict[str, str]:
        meeting_id = requested.meeting_id
        # Reserve the single demo user's start/stop operations across the remote POST.
        async with live_lock:
            meeting = await require_meeting(meeting_id, store)
            if meeting.status not in {"scheduled", "failed"} or get_runner(meeting_id) is not None:
                return {"status": meeting.status}
            # If the first POST failed while a second waited on the lock, the
            # second is still a duplicate. A fresh Try again sees the saved failure.
            if meeting.status == "failed" and (
                requested.status != "failed" or requested.ended_at != meeting.ended_at
            ):
                return {"status": meeting.status}
            if live_runner_active():
                raise HTTPException(status_code=409, detail="Another live meeting is running")
            if not meeting.meeting_url:
                raise HTTPException(status_code=400, detail="Missing meeting URL")
            await store.update_meeting(
                meeting_id,
                status="joining",
                status_since=utc_now(),
                error=None,
                ended_at=None,
                vexa_status=None,
            )
            logger.info("Meeting %s status=joining bot requested", meeting_id)
            try:
                platform, native_id, raw = await vexa.request_bot(
                    meeting.meeting_url, meeting.passcode, meeting.bot_name
                )
            except VexaError as exc:
                await store.update_meeting(
                    meeting_id, status="failed", error=str(exc), ended_at=utc_now()
                )
                logger.warning(
                    "Meeting %s status=failed bot request failed HTTP %s",
                    meeting_id,
                    exc.status_code,
                )
                raise HTTPException(status_code=502, detail=str(exc)) from exc

            try:
                started = await store.update_meeting(
                    meeting_id,
                    platform=platform,
                    native_meeting_id=native_id,
                    vexa_status=raw.get("status"),
                    status="live" if raw.get("status") == "active" else "joining",
                    status_since=utc_now(),
                )
                if started is None:
                    raise HTTPException(status_code=404, detail="Meeting not found")
                logger.info(
                    "Meeting %s status=%s vexa_status=%s",
                    meeting_id,
                    started.status,
                    started.vexa_status,
                )
                source = VexaLiveSource(started, vexa, store=store, leave_on_stop=True)
                launch(started, source, store)
            except (Exception, asyncio.CancelledError):
                # No runner owns the bot if persistence or startup failed after POST.
                try:
                    await vexa.stop_bot(platform, native_id)
                except VexaError:
                    logger.error("Could not release bot for meeting %s", meeting_id)
                raise
            return {"status": started.status}

    @app.post("/meetings/{meeting_id}/start", status_code=202)
    async def start_meeting(
        meeting: MeetingDep,
        store: StoreDep,
        speed: Annotated[float, Query(ge=0, allow_inf_nan=False)] = 1.0,
    ) -> dict[str, str]:
        if meeting.source_kind == "replay_audio":
            raise HTTPException(
                status_code=400, detail="Audio replay is not supported; use replay_transcript"
            )
        if meeting.source_kind == "live":
            return await start_live(meeting, store)
        path = await asyncio.to_thread(replay_path, settings.FIXTURES_DIR, meeting.replay_name)
        # Reserve the runner synchronously after the last await. A fast replay
        # can already have finished by the time a duplicate start gets here.
        meeting = await require_meeting(meeting.meeting_id, store)
        if meeting.status not in {"scheduled", "failed"}:
            return {"status": meeting.status}
        if get_runner(meeting.meeting_id) is not None:
            return {"status": "live"}
        source = TranscriptFileSource(meeting.meeting_id, path, speed=speed)
        launch(meeting, source, store)
        return {"status": "live"}

    async def stop_live(meeting_id: str, store: Store, *, joined: bool) -> dict[str, str]:
        async with live_lock:
            meeting = await require_meeting(meeting_id, store)
            if meeting.status not in {"joining", "live"}:
                return {"status": meeting.status}
            runner = get_runner(meeting_id)
            try:
                if runner is not None and isinstance(runner.source, VexaLiveSource):
                    await runner.source.leave()
                elif meeting.platform and meeting.native_meeting_id:
                    # After an API restart, drain the last snapshot through the same runner.
                    source = VexaLiveSource(meeting, vexa, store=store, leave_on_stop=True)
                    await source.leave()
                    runner = launch(meeting, source, store)
            except VexaError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            if joined and meeting.joined_at is None:
                await store.update_meeting(meeting_id, joined_at=utc_now())
            if runner is not None:
                await runner.stop()
            else:
                await store.update_meeting(meeting_id, status="ended", ended_at=utc_now())
                logger.info("Meeting %s status=ended", meeting_id)
            return {"status": (await require_meeting(meeting_id, store)).status}

    @app.post("/meetings/{meeting_id}/im-in")
    async def im_in(meeting: MeetingDep, store: StoreDep) -> dict[str, str]:
        if meeting.source_kind != "live":
            raise HTTPException(status_code=400, detail="Only live meetings have a bot")
        return await stop_live(meeting.meeting_id, store, joined=True)

    @app.post("/meetings/{meeting_id}/stop")
    async def stop_meeting(meeting: MeetingDep, store: StoreDep) -> dict[str, str]:
        if meeting.source_kind == "live":
            return await stop_live(meeting.meeting_id, store, joined=False)
        runner = get_runner(meeting.meeting_id)
        if runner is not None:
            await runner.stop()
            meeting = await require_meeting(meeting.meeting_id, store)
        return {"status": meeting.status}

    @app.post("/meetings/{meeting_id}/summary", response_model=Summary)
    async def regenerate_summary(meeting: MeetingDep, store: StoreDep) -> dict[str, JsonValue]:
        if meeting.status != "ended" or get_runner(meeting.meeting_id) is not None:
            raise HTTPException(status_code=409, detail="Wait until the meeting has ended")
        try:
            summary = await summarize_saved(meeting, store)
        except Exception as exc:  # noqa: BLE001 - Keep provider and validation details private.
            error = summary_failure(meeting.meeting_id, exc)
            # Preserve any previous successful summary if regeneration fails.
            await store.update_meeting(meeting.meeting_id, summary_error=error)
            raise HTTPException(status_code=502, detail=error) from None
        await store.update_meeting(meeting.meeting_id, summary=summary, summary_error=None)
        return summary

    @app.get("/meetings/{meeting_id}/transcript")
    async def get_transcript(
        meeting: MeetingDep,
        store: StoreDep,
        after_seq: Annotated[int, Query(ge=-1)] = -1,
        limit: Annotated[int, Query(ge=1)] = 500,
    ) -> list[TranscriptLine]:
        return await store.get_transcript(meeting.meeting_id, after_seq, limit)

    @app.get("/meetings/{meeting_id}/alerts")
    async def list_alerts(meeting: MeetingDep, store: StoreDep) -> list[Alert]:
        return await store.list_alerts(meeting.meeting_id)

    @app.get("/meetings/{meeting_id}/alerts/{alert_id}")
    async def get_alert(
        meeting: MeetingDep, alert_id: str, store: StoreDep, response: Response
    ) -> AlertDetail:
        alert = await store.get_alert(meeting.meeting_id, alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="Alert not found")
        response.headers["Cache-Control"] = "no-store"
        audio_url = None
        if alert.audio_key:
            try:
                audio_url = await polly.presigned_audio_url(alert.audio_key)
            except polly.AUDIO_ERRORS as exc:
                logger.warning(
                    "Could not sign audio for alert %s (%s)", alert_id, type(exc).__name__
                )
        return AlertDetail(
            **alert.model_dump(),
            meeting_url=meeting.meeting_url,
            display_name=meeting.display_name,
            audio_url=audio_url,
            selfie_url=await selfies.photo_url(settings, meeting.selfie_key),
        )

    @app.post("/meetings/{meeting_id}/alerts/{alert_id}/feedback")
    async def feedback(
        meeting: MeetingDep, alert_id: str, body: FeedbackInput, store: StoreDep
    ) -> Alert:
        alert = await store.update_alert(meeting.meeting_id, alert_id, feedback=body.verdict)
        if alert is None:
            raise HTTPException(status_code=404, detail="Alert not found")
        if body.verdict == "down":
            async with user_lock:
                user = await store.get_user(meeting.user_id)
                user.recent_thumbs_down.append(
                    {"rule": alert.rule, "quote": alert.quote, "reason": alert.reason}
                )
                await store.put_user(user)
        return alert

    @app.get("/users/me")
    async def get_user(store: StoreDep) -> User:
        return await store.get_user("demo")

    async def replace_subscription(
        store: Store, endpoint: str, subscription: PushSubscription | None
    ) -> User:
        async with user_lock:
            user = await store.get_user("demo")
            user.push_subscriptions = [
                item for item in user.push_subscriptions if item["endpoint"] != endpoint
            ]
            if subscription is not None:
                user.push_subscriptions.append(
                    subscription.model_dump(by_alias=True, exclude_unset=True)
                )
            await store.put_user(user)
            return user

    @app.post("/users/me/push-subscriptions")
    async def subscribe(body: PushSubscription, store: StoreDep) -> User:
        return await replace_subscription(store, body.endpoint, body)

    @app.delete("/users/me/push-subscriptions")
    async def unsubscribe(body: PushEndpoint, store: StoreDep) -> User:
        return await replace_subscription(store, body.endpoint, None)

    return app
