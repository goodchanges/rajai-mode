# AGENTS.md: Rajai Mode

Codex reads this file before every task. It holds the decisions that are already made. Do not change them unless the prompt you are given says so. If something here turns out to be wrong in practice (an API behaves differently), stop, explain what you found, and propose the smallest change.

## What we are building

Rajai Mode sends an honest AI notetaker into an online meeting (Google Meet, Zoom, Teams) that the user can't be fully present for. It listens, and wakes the user only when something matters, based on rules the user writes in plain language. After the meeting it writes a summary.

Hackathon: Winter Hacks (AWS). Deadline: midnight IST, Sunday 20 December 2026. Judges only see a demo video under 3 minutes, the repo and a write-up. Reliability of the demo path matters more than features.

## Hard rules (never break these)

1. **The bot never pretends to be the user.** Its name is always `"<display_name> - AI notetaker"`, built on the server. (No parentheses: Microsoft Teams rejects guest names with "(" or ")" and the bot then cannot join. Teams allows only letters, numbers, spaces and - ' _ @ . The server strips any other character from display_name before building the name.) The API must reject or override any other bot name. No cloned voice, no animated face, no speaking in the meeting.
2. **No secrets in git.** Keys go in `.env` files that are git-ignored. Only `.env.example` files with placeholder values are committed.
3. **No meeting audio in git.** `fixtures/*.wav`, `*.mp3`, `*.m4a`, `*.webm` are git-ignored. Transcript JSON fixtures are fine.
4. **Don't guess external APIs.** For Vexa, read the cloned repo's source and docs. For AWS, use boto3's documented parameters. If unsure, write a tiny probe script and run it.
5. **Every task ends green.** Run `pytest` for `api/` and `npm run lint` + `npm run build` for `web/` when you touched them. Report the commands you ran and their results.
6. **Small, reviewable changes.** Don't rewrite files you weren't asked to touch. Don't add dependencies beyond the list below without saying why.

## Locked stack

| Part | Choice |
| --- | --- |
| Backend | Python 3.12+, FastAPI, uvicorn, pydantic v2, pydantic-settings, boto3, `faster-whisper` (local speech-to-text, CPU), `rapidfuzz`, `jellyfish`, `pywebpush`, `httpx`, `python-dotenv` |
| Backend tests | pytest, pytest-asyncio, `moto[dynamodb,s3,sqs,scheduler]`, ruff |
| Frontend | Next.js (App Router, TypeScript), Tailwind CSS, `output: "standalone"`, runs in Docker on the EC2 server behind its own CloudFront distribution (Amplify's new console served it as static files, so it's not used) |
| Meeting bot | Vexa 0.12, self-hosted on one EC2 server with `make all` |
| Speech-to-text | **faster-whisper on CPU** (open source). Amazon Transcribe is blocked for this account by a service control policy (batch and streaming), and the GPU instance quota is 0. Fixtures are made locally with faster-whisper; live meetings use Vexa's bundled transcription service, or our `stt-adapter/` (an OpenAI-compatible faster-whisper server) if Vexa's can't run on CPU. Pass the user's name and nicknames as the initial prompt so names are spelled right. |
| AI | Amazon Bedrock Converse API. Fast check: `BEDROCK_FAST_MODEL_ID` (default `apac.amazon.nova-lite-v1:0`). Summary: `BEDROCK_SUMMARY_MODEL_ID` (default `apac.amazon.nova-pro-v1:0`). Model IDs come from env, never hard-coded elsewhere. |
| Voice | Amazon Polly, neural voice `Kajal` (en-IN) |
| Wake-up | Web push with a loud alarm and the Polly voice message. No phone calls: Amazon Connect is not used (the account can't enable it). |
| Push | Web Push (VAPID) with a service worker |
| Scheduling | EventBridge Scheduler one-time schedule → SQS queue → backend long-polls SQS |
| Storage | DynamoDB (on-demand) and one S3 bucket |
| HTTPS for the API | CloudFront in front of the EC2 backend |
| Infra as code | One CloudFormation template: `infra/template.yaml` |
| AWS region | `ap-southeast-2` (Sydney) for everything. The account's organization blocks every other region with a service control policy, including us-east-1. Bedrock uses the `apac.` cross-region inference profiles. |

## Repo layout

```
AGENTS.md
README.md
.gitignore
api/                      FastAPI backend
  app/
    main.py               app factory, routes, lifespan (starts SQS poller)
    config.py             Settings from env (pydantic-settings style, no globals elsewhere)
    models.py             pydantic models shared by routes, engine and store
    store/                Store protocol + DynamoStore + MemoryStore
    sources/              TranscriptSource protocol + transcript_file.py, audio_replay.py, vexa_live.py
    engine/               name_check.py, ai_check.py, noise.py, runner.py (MeetingRunner)
    alerts/               polly.py, webpush.py, dispatcher.py
    bedrock.py            thin Converse wrapper
    summary.py
    vexa_client.py
    scheduler.py          EventBridge Scheduler + SQS poller
  scripts/                one-off CLIs (make_fixture.py, eval_wake.py, test_push.py, ...)
  tests/
  requirements.txt
  requirements-dev.txt
  Dockerfile
  .env.example
stt-adapter/              only if needed: OpenAI-compatible /v1/audio/transcriptions backed by faster-whisper on CPU (day 2)
web/                      Next.js app
infra/template.yaml       CloudFormation
deploy/ec2/               setup script, docker-compose.yml for api (+ stt-adapter if used)
fixtures/                 practice transcript JSON + expected moments (audio git-ignored)
docs/                     architecture picture, write-up
codex-prompts/            the prompts that drive this build
```

## Core interfaces (keep these shapes)

```python
# app/models.py (sketch; fields may grow, names must not change)
class TranscriptLine(BaseModel):
    meeting_id: str
    seq: int                 # 0,1,2... in arrival order
    speaker: str             # "Speaker 1" if unknown
    text: str
    start_s: float           # seconds from meeting start (meeting clock)
    end_s: float

class Rule(BaseModel):
    id: str
    text: str                # plain language, written by the user
    level: Literal["call", "notify", "summary"]

class WakeDecision(BaseModel):
    wake: bool
    level: Literal["call", "notify", "summary"] | None
    rule: str | None         # rule text or "auto: <default rule>"
    reason: str | None
    quote: str | None        # must be a verbatim substring of the transcript window

# app/sources/base.py
class TranscriptSource(Protocol):
    async def lines(self) -> AsyncIterator[TranscriptLine]: ...
    async def stop(self) -> None: ...
```

- The wake engine runs on the **meeting clock** (`start_s`), not wall time. In live mode they are almost the same; in replay at 10x speed the engine still checks every 15 meeting-seconds. This keeps evals deterministic.
- `MeetingRunner` owns one meeting: reads lines from a source strictly in order, saves them, runs the name check on each line, runs the AI check every 15 meeting-seconds (or right away after a name hit that looks like a question or request, at most once per 5 s), applies noise control, dispatches alerts, and writes the summary when the source ends.
- The runner **awaits** each AI check before reading the next line, so a check's window is exactly what was said up to that point, at any replay speed. Sources buffer internally (an `asyncio.Queue` fed by their own capture task), so capture never stalls while a check runs. Alert delivery runs in background tasks so it never delays the next check.
- One AI check returns a **list** of WakeDecisions (0 to 3), so two triggers in the same window both fire. NoiseGate is applied to each item in order. Bedrock calls use temperature 0.
- Every alert stores `at_s`: the meeting-time (end_s of the newest line in its window) when it fired.
- The store has two implementations with the same interface: `DynamoStore` (real) and `MemoryStore` (tests and offline dev, selected by `STORE=memory`).

## Data (DynamoDB, names from env, prefix `rajai-`)

| Table | Keys | Holds |
| --- | --- | --- |
| `rajai-meetings` | `meeting_id` | user_id, meeting_url, passcode, platform, native_meeting_id, display_name, nicknames, bot_name, rules, auto_mode, start_at (UTC ISO), status, vexa_status, error, source_kind, replay_name, selfie_key, schedule_name, summary, summary_error, created_at, joined_at, ended_at |
| `rajai-transcript` | `meeting_id` + `seq` (number) | speaker, text, start_s, end_s |
| `rajai-alerts` | `meeting_id` + `alert_id` (time-sortable) | level, rule, reason, quote, at_s, created_at, audio_key, delivery results, feedback (`up`/`down`/null) |
| `rajai-users` | `user_id` | push_subscriptions, recent_thumbs_down (capped at 20) |

Meeting `status`: `scheduled → joining → live → ended` or `failed` or `cancelled`. The demo runs as one user, `user_id = "demo"`. No sign-in.

## Environment variables (backend)

All listed in `api/.env.example`. Never read `os.environ` outside `config.py`.

`AWS_REGION`, `STORE` (`dynamo`|`memory`), `API_KEY` (shared secret the web app sends as `X-API-Key`), `TABLE_MEETINGS`, `TABLE_TRANSCRIPT`, `TABLE_ALERTS`, `TABLE_USERS`, `S3_BUCKET`, `BEDROCK_FAST_MODEL_ID`, `BEDROCK_SUMMARY_MODEL_ID`, `WHISPER_MODEL` (default `small.en`), `WHISPER_COMPUTE_TYPE` (default `int8`), `POLLY_VOICE_ID` (default `Kajal`), `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, `WEB_BASE_URL`, `VEXA_API_URL` (default `http://127.0.0.1:18056`), `VEXA_API_KEY`, `SCHEDULER_QUEUE_URL`, `SCHEDULER_QUEUE_ARN`, `SCHEDULER_ROLE_ARN`, `JOIN_EARLY_SECONDS` (default 60), `AI_CHECK_INTERVAL_S` (default 15), `CALL_COOLDOWN_S` (default 300), `RUN_SCHEDULER_POLLER` (default false; true only on the server, so a laptop never consumes schedule messages), `FIXTURES_DIR` (repo-root `fixtures/` locally, `/app/fixtures` in the container).

## Vexa facts (checked 17 Dec 2026 against Vexa 0.12 docs; verify in the cloned repo)

- Install: `git clone --branch v0.12.28 https://github.com/Vexa-ai/vexa.git && cd vexa && make all`. Run `make all` at the Vexa repo root. Its configuration is `deploy/compose/.env`. Needs Docker ≥ 26 and `make`. Ubuntu 24.04 is the target. Ports bind to 127.0.0.1: API gateway `18056`, admin API `18057`.
- API key: from `vexa/deploy/compose/`, run `ADMIN_TOKEN="$(sed -n 's/^ADMIN_TOKEN=//p' .env)" make -s provision-token` to print a `vxa_...` key. Header: `X-API-Key`.
- Send a bot: `POST /bots` with `meeting_url` (Vexa parses platform and id), optional `passcode` (exact spelling), `bot_name`, `language`, `automatic_leave.max_time_left_alone` (ms).
- Transcript: poll `GET /transcripts/{platform}/{native_meeting_id}` → `segments[]` with `segment_id`, `speaker`, `text`, `start`, `end`, `completed`. Drafts have `completed: false`. There is no WebSocket stream today; poll every 2 s.
- Stop: `DELETE /bots/{platform}/{native_meeting_id}`.
- Meeting status values: `requested`, `joining`, `awaiting_admission`, `active`, `stopping`, `completed`, `failed` (and others).
- Speech-to-text is a separate service: `TRANSCRIPTION_SERVICE_URL` + `TRANSCRIPTION_SERVICE_TOKEN` in `vexa/deploy/compose/.env`, pointing at any OpenAI-compatible `/v1/audio/transcriptions` endpoint. Without it `POST /bots` returns 503.
- Our server is CPU-only (GPU quota is 0) and small: m7i-flex.large, 2 vCPU / 8 GB, because the account is on the AWS Free plan (only free-tier instance types can launch). Live speech-to-text uses `base.en` int8; one bot at a time; add a 4 GB swap file. Run Vexa's transcription on CPU with a small English model.
- Tested 19 Dec on our server: **Microsoft Teams works** (teams.live.com link with `?p=` passcode; the bot waits in the lobby and the host admits it). **Google Meet fails** for meetings hosted by a personal Gmail account: Google answers the signed-out bot with 403 "The caller does not have permission" and the join button never appears. Meet would need Vexa's authenticated-bot mode (a dedicated Google account). **The demo uses Teams.** Use Teams links in examples and checks.
- Not supported: custom bot image or video tile, sending chat messages, speaking. Don't build features that need them.

## Style

- Python: type hints everywhere, `ruff`-clean, small functions, async where I/O happens. Log with the standard `logging` module, one logger per module. Never log full transcripts at INFO.
- TypeScript: strict mode, server components by default, client components only where needed.
- User-facing text: short, plain English, no emoji in the UI except the thumbs on the feedback buttons.
