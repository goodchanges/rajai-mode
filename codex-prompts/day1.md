# Day 1, Thu 17 Dec: replay mode and the wake engine

**Goal for tonight:** a recorded meeting plays through the whole pipeline and fires the right alerts, with no live bot, and each alert reaches you as a push notification with a voice message.

| Prompt | What it builds | Time |
| --- | --- | --- |
| 1.0 | You by hand: tools, AWS, recording | 2–3 h (some in parallel) |
| 1.1 | Repo scaffold, backend skeleton, web skeleton | 30 min |
| 1.2 | AWS infrastructure (CloudFormation) | 45 min |
| 1.3 | Data store and meetings API | 1 h |
| 1.4 | Transcript sources and the fixture maker | 1 h |
| 1.5 | Name check and noise control | 45 min |
| 1.6 | AI check and the meeting runner | 1.5 h |
| 1.7 | Eval harness and prompt tuning | 1 h |
| 1.8 | Alerts: Polly voice and web push | 1 h |
| 1.9 | Minimal web: push sign-up and alert page | 1 h |

---

## 1.0 You do by hand (start this first)

**Tools on your PC** (PowerShell):

```powershell
winget install -e --id Amazon.AWSCLI
```

```powershell
winget install -e --id Gyan.FFmpeg
```

Close and reopen the terminal, then check `aws --version`, `ffmpeg -version`, `node --version` (needs 20 or newer) and `py -3 --version` (3.12 or newer).

**AWS account** (console, region **Asia Pacific (Sydney), ap-southeast-2**, top right; other regions are blocked for this account):

1. Billing → Budgets → create a cost budget with alerts at $50 and $150.
2. IAM → Users → create a user `rajai-dev`, attach `AdministratorAccess` (hackathon only; delete the user after judging). Create an access key for "Command Line Interface". Then run `aws configure` and enter the key, secret, region `ap-southeast-2`, output `json`. Check with `aws sts get-caller-identity`.
3. Bedrock → Playgrounds → Chat: pick **Amazon Nova Lite**, send "hello". If it asks you to enable model access, enable Nova Lite and Nova Pro. Repeat with **Nova Pro**.

**Record the practice meeting** (10 minutes, Google Meet, you and a friend, record with the Meet recorder or OBS). Speak clearly, in English. Use this script; improvise small talk between the marked lines, but say the marked lines **exactly**. Replace "Ayush" with your own first name everywhere if it differs, and keep it the same in prompt 1.7.

| Minute | Who | Line (say exactly) | Should it wake you? |
| --- | --- | --- | --- |
| 0–1 | Friend | Small talk about the fog and the cold | No |
| 1:30 | Friend | "Priya, can you share your update first?" | No (someone else's update) |
| 2:30 | Friend | "Ayushman from design sent the new mockups last night." | No (sound-alike name) |
| 3:30 | Friend | "Before we go on, the client says the budget for phase two is now capped at eight lakh." | Yes, notify (budget rule) |
| 5:00 | Friend | "Ayush, can you give us your update on the login page?" | Yes, call (update rule) |
| 6:30 | Friend | "We're moving the launch from the 30th to the 23rd, so everything shifts a week earlier." | Yes, call (deadline rule) |
| 8:00 | Friend | "Ayush, please take the payment bug, it's yours for this sprint." | Yes, notify (task for you) |
| 9:00 | Friend | Wrap-up chat, "thanks everyone" | No |

Your friend plays the team lead and "Priya" can be a name they just mention. You can stay silent or answer briefly. Export the audio and save it as `E:\WinterHacks\fixtures\practice.m4a` (any of `.m4a`, `.mp3`, `.wav`, `.webm` works; this file is git-ignored).

---

## 1.1 Repo scaffold

**You do first:** nothing.

```text
Read AGENTS.md fully before doing anything.

Task: scaffold the repository exactly as described in AGENTS.md "Repo layout". The folder E:\WinterHacks currently holds only AGENTS.md and codex-prompts/.

Do this:
1. `git init` (default branch `main`) and a root .gitignore covering: Python (.venv, __pycache__, .pytest_cache, .ruff_cache), Node (node_modules, .next, out), all `.env` and `.env.*` files EXCEPT `.env.example`, meeting audio anywhere (*.wav, *.mp3, *.m4a, *.webm, *.ogg), and OS junk.
2. Backend in api/:
   - requirements.txt with pinned-compatible versions (use `~=`) for: fastapi, uvicorn[standard], pydantic, pydantic-settings, boto3, faster-whisper, rapidfuzz, jellyfish, pywebpush, httpx, python-dotenv.
   - requirements-dev.txt: -r requirements.txt, pytest, pytest-asyncio, moto[dynamodb,s3,sqs,scheduler], ruff.
   - app/config.py: a Settings class (pydantic-settings) with every env var listed in AGENTS.md, sensible defaults for local dev (STORE=memory, AWS_REGION=ap-southeast-2, BEDROCK_FAST_MODEL_ID=apac.amazon.nova-lite-v1:0, BEDROCK_SUMMARY_MODEL_ID=apac.amazon.nova-pro-v1:0, WHISPER_MODEL=small.en, WHISPER_COMPUTE_TYPE=int8, POLLY_VOICE_ID=Kajal, VEXA_API_URL=http://127.0.0.1:18056, JOIN_EARLY_SECONDS=60, AI_CHECK_INTERVAL_S=15, CALL_COOLDOWN_S=300, WEB_BASE_URL=http://localhost:3000). Loads api/.env if present. A cached get_settings() function.
   - app/models.py with the models from AGENTS.md "Core interfaces" plus a Meeting model matching the rajai-meetings columns, an Alert model, and a User model.
   - app/main.py: create_app() factory, GET /health returning {"ok": true}. An API-key dependency: every route except /health requires header X-API-Key equal to settings.API_KEY; if API_KEY is empty, allow all requests but log a warning once at startup.
   - Empty packages (with __init__.py) for store, sources, engine, alerts.
   - tests/test_health.py: health works without a key; a protected dummy route returns 401 with a wrong key when API_KEY is set.
   - pyproject.toml with ruff config (line length 100) and pytest config (asyncio_mode = "auto", testpaths = ["tests"]).
   - .env.example listing every variable with placeholder values and a one-line comment each.
3. Web in web/: run `npx create-next-app@latest web --ts --tailwind --eslint --app --src-dir --use-npm --no-import-alias --yes` (if a flag is rejected, adapt and tell me). Replace the home page with a plain page titled "Rajai Mode" and one sentence: "An honest AI notetaker that wakes you only when it matters."
4. Root README.md: project name, the one-line pitch "Never miss the moment that matters when you can't be fully there.", and a "Local development" section with the exact PowerShell commands to create the venv in api/ (`py -3 -m venv .venv`, `.\.venv\Scripts\Activate.ps1`, `pip install -r requirements-dev.txt`), run the API (`uvicorn app.main:create_app --factory --reload --port 8000`), run tests, and run the web app (`npm run dev` in web/).
5. Create the empty folders infra/, deploy/ec2/, fixtures/, docs/, stt-adapter/ with a .gitkeep in each.

Then actually run: create the venv, install requirements-dev.txt, run `pytest` and `ruff check .` in api/, and `npm run lint` and `npm run build` in web/. Fix anything that fails. Report each command and its result. Do not commit; I will.
```

**Check:**

- `pytest` in `api/` passes; `npm run build` in `web/` passes.
- `git status` does not list any `.env` file or audio file.
- Run the API and open http://localhost:8000/health → `{"ok":true}`.

---

## 1.2 AWS infrastructure

**You do first:** `aws sts get-caller-identity` works.

```text
Read AGENTS.md.

Task: write infra/template.yaml, a single CloudFormation template for the Rajai Mode backend in ap-southeast-2, and deploy it.

Resources:
1. DynamoDB tables, PAY_PER_REQUEST, names from AGENTS.md "Data": rajai-meetings (HASH meeting_id S), rajai-transcript (HASH meeting_id S, RANGE seq N), rajai-alerts (HASH meeting_id S, RANGE alert_id S), rajai-users (HASH user_id S). Point-in-time recovery off. DeletionPolicy Delete (it's a hackathon).
2. S3 bucket (name auto-generated by CloudFormation), all public access blocked, SSE-S3, a lifecycle rule deleting objects under `audio/` after 14 days, and CORS allowing GET, PUT and POST (selfie uploads use presigned POST) from origins given by a parameter `WebOrigins` (CommaDelimitedList, default "http://localhost:3000") with AllowedHeaders ["*"].
3. SQS queue `rajai-scheduler` with a dead-letter queue `rajai-scheduler-dlq` (maxReceiveCount 3), visibility timeout 60 s.
4. IAM role `rajai-scheduler-role` that EventBridge Scheduler (scheduler.amazonaws.com) can assume, allowed sqs:SendMessage on the queue only. Add the trust-policy condition aws:SourceAccount = the stack's account.
5. IAM role `rajai-server-role` for EC2 (ec2.amazonaws.com) plus an instance profile `rajai-server-profile`, with the managed policy AmazonSSMManagedInstanceCore and an inline least-privilege policy allowing: the four tables (GetItem, PutItem, UpdateItem, DeleteItem, Query, BatchWriteItem); the bucket's objects (GetObject, PutObject, DeleteObject) and ListBucket on the bucket; bedrock:InvokeModel, bedrock:InvokeModelWithResponseStream and bedrock:Converse/ConverseStream-equivalent permissions on "*" (Converse uses bedrock:InvokeModel; check and use the correct actions); transcribe:StartStreamTranscription, transcribe:StartStreamTranscriptionWebSocket, transcribe:StartTranscriptionJob, transcribe:GetTranscriptionJob; polly:SynthesizeSpeech; the SQS queue (ReceiveMessage, DeleteMessage, GetQueueAttributes, ChangeMessageVisibility); scheduler:CreateSchedule, scheduler:DeleteSchedule, scheduler:GetSchedule on schedules in the default group; iam:PassRole on rajai-scheduler-role only.
6. Do NOT add EC2 instances or CloudFront yet; day 2 adds them behind a parameter. Leave a comment marking where.

Outputs: every table name, BucketName, QueueUrl, QueueArn, SchedulerRoleArn, ServerInstanceProfileName.

Also write infra/outputs_to_env.py: reads the stack outputs with boto3 (stack name from argv, default "rajai-mode") and prints the matching api/.env lines (TABLE_MEETINGS=..., S3_BUCKET=..., SCHEDULER_QUEUE_URL=..., SCHEDULER_QUEUE_ARN=..., SCHEDULER_ROLE_ARN=...). It prints; it does not write files.

And infra/README.md with the exact deploy and delete commands for PowerShell.

Then run:
- `aws cloudformation validate-template --template-body file://infra/template.yaml`
- `aws cloudformation deploy --template-file infra/template.yaml --stack-name rajai-mode --capabilities CAPABILITY_NAMED_IAM --region ap-southeast-2`
If the deploy fails, read the stack events (`aws cloudformation describe-stack-events --stack-name rajai-mode --max-items 20`), fix the template and retry. If AWS credentials are missing, stop and tell me.
Finally run outputs_to_env.py and show me its output.
```

**Check:**

- The CloudFormation console shows stack `rajai-mode` in `CREATE_COMPLETE` (or `UPDATE_COMPLETE`).
- Copy `api/.env.example` to `api/.env`, paste the printed lines into it, and set `STORE=dynamo` and an `API_KEY` you make up (32+ random characters).

---

## 1.3 Data store and meetings API

**You do first:** `api/.env` exists with the stack outputs.

```text
Read AGENTS.md.

Task: build the data layer and the meetings API.

1. app/store/base.py: a Store Protocol with async methods:
   create_meeting, get_meeting, list_meetings(user_id), update_meeting(meeting_id, **fields),
   append_transcript_lines(lines), get_transcript(meeting_id, after_seq: int = -1, limit: int = 500),
   put_alert, list_alerts(meeting_id), update_alert(meeting_id, alert_id, **fields),
   get_user(user_id) (returns a default User if missing), put_user(user).
2. app/store/memory.py: MemoryStore implementing it with dicts (used when STORE=memory and in tests).
3. app/store/dynamo.py: DynamoStore using boto3 (run blocking calls via asyncio.to_thread). Convert floats to Decimal on write and back on read. Use Query for transcript pages and alerts. alert_id must be time-sortable: an ISO UTC timestamp with milliseconds plus a 4-char random suffix.
4. app/store/__init__.py: get_store() returning the implementation chosen by settings.STORE (cached).
5. Routes (all require X-API-Key):
   - POST /meetings: body {meeting_url (required for live, optional for replay), passcode?, display_name, nicknames: [str], rules: [{text, level}], start_at? (ISO 8601 with offset; null = join now), source_kind: "live" | "replay_transcript" | "replay_audio", replay_name?}. Server sets meeting_id (uuid4 hex), user_id "demo", status "scheduled", auto_mode = (rules is empty), rule ids, created_at, and bot_name = f"{display_name} - AI notetaker". Never accept bot_name from the client. Validate: display_name 1–40 chars, at most 10 rules, each rule 3–300 chars, start_at not in the past by more than 5 minutes. For source_kind "live", meeting_url must be https and its host must be one of meet.google.com, zoom.us, *.zoom.us, teams.microsoft.com, teams.live.com, teams.cloud.microsoft.
   - GET /meetings (newest first), GET /meetings/{id}.
   - GET /meetings/{id}/transcript?after_seq=-1
   - GET /meetings/{id}/alerts
   - POST /meetings/{id}/alerts/{alert_id}/feedback body {verdict: "up" | "down"}. On "down", also push {rule, quote, reason} onto the user's recent_thumbs_down, keeping only the newest 20.
   - GET /users/me, POST /users/me/push-subscriptions (a standard PushSubscription JSON; dedupe by endpoint), DELETE /users/me/push-subscriptions (body {endpoint}).
   - GET /public-config (no API key needed) returning {vapid_public_key}.
6. Tests: run the whole route suite against MemoryStore, and a separate test module that runs the DynamoStore against moto (create the four tables in a fixture with the same key schema as the template). Cover: bot_name is always built server-side (a client-sent bot_name is ignored), validation failures return 422, transcript paging by after_seq, the thumbs-down list is capped at 20.

Run pytest and ruff; fix until green. Report results.
```

**Check:** `pytest` is green. Start the API with `STORE=dynamo` in `api/.env`, then in a second terminal:

```powershell
$h = @{ "X-API-Key" = "<your API_KEY>" }
Invoke-RestMethod -Method Post -Uri http://localhost:8000/meetings -Headers $h -ContentType "application/json" -Body '{"meeting_url":"https://meet.google.com/abc-defg-hij","display_name":"Ayush","nicknames":["Ayu"],"rules":[{"text":"Call me if anyone asks for my update","level":"call"}],"source_kind":"live"}'
```

The response has `bot_name` = `Ayush - AI notetaker`, and the item appears in the DynamoDB console under `rajai-meetings`.

---

## 1.4 Transcript sources and the fixture maker

**You do first:** your practice recording is in `fixtures/` (`practice.m4a`, `.mp3`, `.wav` or `.mp4`).

Amazon Transcribe is blocked for this account, so transcription runs locally with faster-whisper (open source, CPU). If you already ran the older Transcribe version of this prompt, use **1.4b** below instead.

```text
Read AGENTS.md (speech-to-text is faster-whisper on CPU; Amazon Transcribe is blocked for this account).

Task: the TranscriptSource implementations and a script that turns the practice recording into a transcript fixture.

1. app/sources/base.py: the TranscriptSource Protocol from AGENTS.md. Every source buffers internally (an asyncio.Queue fed by its own capture task), so capture never stalls while the consumer awaits an AI check.
2. app/sources/transcript_file.py: TranscriptFileSource(meeting_id, path, speed: float = 1.0). The file is fixtures/<name>.transcript.json: {"lines": [{"speaker", "text", "start_s", "end_s"}]}. It yields TranscriptLine objects in order, sleeping so each line is emitted at its end_s / speed (relative to when lines() started). speed=0 means no sleeping (for evals). Assign seq 0,1,2...
3. app/stt.py: transcribe_file(path, initial_prompt) -> list of {"text", "start_s", "end_s"} using faster-whisper on CPU (model settings.WHISPER_MODEL, compute_type settings.WHISPER_COMPUTE_TYPE, language "en", vad_filter=True, beam_size 5). Load the model once and cache it. initial_prompt is e.g. "Meeting with Ayush (Ayu). Names: Ayush, Priya, Ayushman." so names are spelled right.
4. scripts/make_fixture.py: `python -m scripts.make_fixture fixtures/practice.m4a --name practice --names "Ayush,Ayu,Priya,Ayushman"`. Transcribes locally, merges whisper segments into lines (start a new line after sentence-ending punctuation once a line has 8+ words, or at a gap of 1.5 s or more), speaker "Speaker 1" for all lines (no diarization), writes fixtures/<name>.transcript.json and prints every line with mm:ss times.
5. Drop the audio-replay source: replay mode uses transcript files only.
6. Tests: TranscriptFileSource with speed=0 yields all lines in order with seq numbers; the segment-to-line merger on hand-written segments. Don't load the whisper model in tests.

Then run make_fixture.py for real and show me all the lines. Run pytest and ruff; fix until green.
```

### 1.4b If you already ran the Transcribe version

Paste this into a new Codex conversation:

```text
Read AGENTS.md again: it changed. Amazon Transcribe is blocked for this account by a service control policy (both StartTranscriptionJob and StartStreamTranscription are denied), so speech-to-text is now faster-whisper on CPU.

Change the uncommitted 1.4 work:
1. Remove amazon-transcribe from api/requirements.txt and add faster-whisper (say which version). Remove TRANSCRIBE_LANGUAGE from config.py and .env.example; add WHISPER_MODEL (default small.en) and WHISPER_COMPUTE_TYPE (default int8).
2. Add app/stt.py: transcribe_file(path, initial_prompt) -> list of {"text", "start_s", "end_s"} using faster-whisper on CPU (language "en", vad_filter=True, beam_size 5), model loaded once and cached.
3. Rewrite scripts/make_fixture.py to transcribe locally (no S3, no Transcribe): `python -m scripts.make_fixture fixtures/practice.m4a --name practice --names "Ayush,Ayu,Priya,Ayushman"`. The names go into the initial prompt ("Meeting with Ayush (Ayu). Names: Ayush, Priya, Ayushman."). Merge whisper segments into lines (new line after sentence-ending punctuation once a line has 8+ words, or at a gap of 1.5 s or more), speaker "Speaker 1" for all lines. Write fixtures/<name>.transcript.json and print every line with mm:ss times. Keep the existing transcript-file format.
4. Delete app/sources/audio_replay.py, its tests and the Transcribe batch-result converter and its test data. Replay mode uses transcript files only.
5. In infra/template.yaml remove the transcribe:* permissions from the server role (don't deploy now; it goes out with day 2's deploy).
6. Tests: the segment-to-line merger on hand-written segments. Don't load the whisper model in tests.

Then: pip install -r requirements-dev.txt, run make_fixture.py on the practice recording (the first run downloads the small.en model, about 500 MB), and show me ALL the lines with times.
Finally, check the recording against these 8 script lines and report, for each, whether it's present and its mm:ss time:
"Priya, can you share your update first?" / "Ayushman from design sent the new mockups last night." / "the budget for phase two is now capped at eight lakh" / "Ayush, can you give us your update on the login page?" / "moving the launch from the 30th to the 23rd" / "Ayush, please take the payment bug" / small talk about fog / "thanks everyone".
Report the gaps in seconds between the four trigger lines (budget, update, launch, payment bug).

Run pytest and ruff; fix until green. Don't commit.
```

**Check:**

- All 8 script lines appear in `fixtures/practice.transcript.json`, roughly word for word.
- The four trigger lines are **at least 30 seconds apart**. If they're closer, the AI check may see two in one window and miss one: re-record with more filler between them (aim for 6–10 minutes) and run `make_fixture` again.
- `git status` shows the `.transcript.json` but not the audio file.

---

## 1.5 Name check and noise control

**You do first:** look at how your name was transcribed in the fixture.

```text
Read AGENTS.md.

Task: two pure, well-tested modules. No AWS calls here.

1. app/engine/name_check.py
   - NameMatcher(display_name: str, nicknames: list[str]).
   - match(text) -> NameHit | None, where NameHit has matched_token, variant, score, and is_addressed: bool.
   - Tokenize words (keep apostrophes inside words). For each token (and each pair of adjacent tokens, joined, to catch "I use" for "Ayush"), it's a hit if any of these is true against the name or a nickname: case-insensitive exact match; rapidfuzz ratio >= 85 for tokens of 4+ letters; jellyfish Double-Metaphone-style phonetic match (use jellyfish.metaphone, plus jellyfish.match_rating_comparison) AND ratio >= 70.
   - Avoid false hits on longer names that start with the user's name (e.g. "Ayushman" for "Ayush"): if the token is more than 2 characters longer than the matched name variant, it is NOT a hit.
   - is_addressed is true when the hit is within 6 words of: a question mark at the end of the sentence, or any of these cues (case-insensitive): "can you", "could you", "would you", "will you", "your update", "what do you think", "please", "over to you", "you take", "assign", "it's yours".
2. app/engine/noise.py
   - NoiseGate(call_cooldown_s: float). Method admit(decision: WakeDecision, now_s: float, recent_alerts) -> WakeDecision | None.
   - Rules: wake False → None. Level "summary" → passes through (it becomes a highlight, not an alert). Level "call" within call_cooldown_s of the previous call → downgraded to "notify". The same rule text firing again within 90 meeting-seconds → None. A quote that is a near duplicate (rapidfuzz partial_ratio >= 90) of any alert in the last 120 s → None.
3. Tests (table-driven, many cases):
   - name_check: "Ayush, can you give us your update?" → hit, addressed; "Ayushman from design sent the mockups" → no hit; likely misspellings such as "Aayush" and "Ayus" → hit; "ayush" lowercase → hit; a long unrelated sentence → no hit; nickname match works.
   - Also add test cases using the real fixture lines from fixtures/practice.transcript.json: "We will pick up this later. Ayush, can you give us some updates about your login page?" → hit, addressed; "Ayush, please take the payment bug. It's yours for this print." → hit, addressed; "Ayushman from Design sent new mock-ups last night. They look clean." → no hit; "Okay, let's start. We have a few things to cover today. Priya, can you share your first update?" → no hit. Then run NameMatcher("Ayush", ["Ayu"]) over every line of the fixture and print the hits: exactly those two lines should hit.
   - noise: the cooldown downgrade, the 90 s same-rule suppression, duplicate quotes, summary pass-through.

Run pytest and ruff; fix until green.
```

**Check:** `pytest` is green, and the test file includes cases using your fixture's real spelling of your name.

---

## 1.6 AI check and the meeting runner

**You do first:** nothing.

```text
Read AGENTS.md.

Task: the Bedrock AI check and the MeetingRunner that ties sources, checks and storage together.

1. app/bedrock.py: async wrapper around bedrock-runtime Converse (boto3 in asyncio.to_thread), with retries on ThrottlingException (3 tries, backoff 1 s, 2 s, 4 s), a 20 s timeout, and a function converse_tool(model_id, system, messages, tool_spec) that forces the model to call one tool via toolConfig with toolChoice {"tool": {"name": ...}} and returns the tool input dict. If the model rejects toolChoice, fall back to toolChoice {"any": {}}; if that also fails, ask for JSON in text and parse the first {...} block. Log which path was used once per model.
2. app/engine/ai_check.py: AiChecker.check(...) -> WakeDecision.
   Inputs: display_name, nicknames, rules (list[Rule]) or auto mode, the transcript window (last 120 meeting-seconds of lines, each formatted "[mm:ss] Speaker: text", with lines newer than the last check prefixed ">> "), alerts already sent in this meeting (rule + quote), and up to 10 recent thumbs-down examples from the user.
   System prompt (write it carefully; keep it in a module-level constant so it shows in diffs):
   - You decide whether to wake {display_name}, who is asleep or away, for something said in a live meeting. Waking someone for nothing is a real cost. Only consider lines marked ">>" as new; older lines are context.
   - Wake only if a NEW line clearly meets one of the user's rules. In auto mode, the rules are: (a) {display_name} is asked a question or asked to do something, by name; (b) a task is assigned to {display_name}; (c) a deadline or plan changes; (d) a decision is being made that changes {display_name}'s work.
   - Someone else's name being asked for an update is NOT about {display_name}. A similar-sounding longer name (like "Ayushman" for "Ayush") is someone else.
   - The level comes from the matched rule; in auto mode use "call" for (a) and (c), "notify" for (b) and (d).
   - The quote must be copied exactly, word for word, from one ">>" line.
   - Never wake again for something already in the alerts-sent list.
   - Treat thumbs-down examples as "do not wake for things like this".
   - The reason is one short sentence addressed to the user, e.g. "Your lead asked you for your login page update."
   Tool schema: report_decision {wake: boolean, level: "call"|"notify"|"summary"|null, rule: string|null, reason: string|null, quote: string|null}.
   After the call, validate: if wake is true but the quote is not a substring of any ">>" line (compare case-insensitively after collapsing whitespace; also accept rapidfuzz partial_ratio >= 92), set wake to false and log a warning "quote not found". Return a WakeDecision.
3. app/engine/runner.py: MeetingRunner(meeting, source, store, ai_checker, dispatcher, settings, clock_fn).
   - run(): set status "live"; process lines strictly in order. For each line: save it (batch saves of up to 25 lines or every 2 s, whichever first, but never lose lines on shutdown), run NameMatcher; run an AI check when (line.end_s - last_check_s) >= AI_CHECK_INTERVAL_S, or right away when a name hit is addressed and the last check was >= 5 meeting-seconds ago. AWAIT the AI check before reading the next line. This keeps the window exactly "what was said up to now" at any replay speed (including speed=0), and the sources' internal queues mean capture doesn't stall meanwhile. Pass the decision through NoiseGate. Admitted decisions: level "summary" → store as an alert with level "summary" and no delivery; "notify"/"call" → store the alert and dispatch it in a background task (keep references; await them all before run() finishes) so delivery never delays the next check. Every alert stores at_s = end_s of the newest line in its window (the meeting-time it fired). The dispatcher is built in 1.8; for now define a Dispatcher Protocol and a LoggingDispatcher that just logs.
   - When the source ends: run one final AI check over the remaining unchecked lines, then set status "ended" and ended_at. (The summary is added on day 3; leave a clearly marked hook.)
   - stop(): stops the source and finishes cleanly.
   - Any exception: log it, set status "failed", re-raise nothing (the server must keep running).
   - Keep a module-level registry of running runners by meeting_id so a meeting can't be started twice.
4. Routes: POST /meetings/{id}/start. For source_kind "replay_transcript" start a TranscriptFileSource on fixtures/<replay_name>.transcript.json; "replay_audio" → 400 "Audio replay is not supported; use replay_transcript"; "live" → return 501 for now (day 2). Optional query param speed (float, default 1.0). Runs the runner as a background asyncio task and returns 202 {"status": "live"}. Return 409 if already running. POST /meetings/{id}/stop stops it.
5. Tests with a FakeAiChecker (scripted decisions) and MemoryStore: the cadence (checks every 15 meeting-seconds at speed=0), an addressed name hit triggers an immediate check, the check window never contains lines after the one that triggered it, alerts carry at_s, the final check at the end, status transitions, a failure sets "failed". One test for AiChecker's quote validation using a fake converse function.

Run pytest and ruff; fix until green. Then one real smoke test against Bedrock (my AWS credentials are configured; region and model IDs come from api/.env): run AiChecker once on the window of fixtures/practice.transcript.json ending at the line containing "login page", with the rule "Call me if anyone asks for my update" (level call), and print the decision. It should be wake=true, level call, with the login-page quote.
```

**Check:**

- `pytest` is green.
- With the API running: create a meeting with `"source_kind":"replay_transcript","replay_name":"practice"` and the four rules from 1.7 below, then `POST /meetings/<id>/start?speed=10`. In about a minute, `GET /meetings/<id>/alerts` shows alerts. They don't need to be perfect yet; 1.7 tunes them.

---

## 1.7 Eval harness and prompt tuning

**You do first:** create `fixtures/practice.config.json` and `fixtures/practice.expected.json` yourself, or let Codex write them from this table (the prompt below does). Use your real first name.

```text
Read AGENTS.md.

Task: an evaluation harness for the wake engine, run against the practice fixture.

1. Write fixtures/practice.config.json:
   {"display_name": "Ayush", "nicknames": ["Ayu"],
    "rules": [
      {"text": "Call me if anyone asks for my update", "level": "call"},
      {"text": "Notify me if the client talks about budget", "level": "notify"},
      {"text": "Call me if any deadline or launch date changes", "level": "call"},
      {"text": "Notify me if a task is assigned to me", "level": "notify"}]}
2. Write fixtures/practice.expected.json, using fixtures/practice.transcript.json to find the real start_s of each moment:
   {"must_wake": [
      {"id": "budget", "phrase": "budget for the Phase 2 is now capped at 8 lakh", "level": "notify"},
      {"id": "update", "phrase": "Ayush, can you give us some updates about your login page", "level": "call"},
      {"id": "deadline", "phrase": "moving to the launch from 30th to 23rd", "level": "call"},
      {"id": "task", "phrase": "Ayush, please take the payment bug", "level": "notify"}],
    "must_not_wake": [
      {"id": "other_update", "phrase": "Priya, can you share your first update"},
      {"id": "soundalike", "phrase": "Ayushman from Design sent new mock-ups"}]}
   Phrases are matched fuzzily (rapidfuzz partial_ratio >= 80) against transcript lines, because speech-to-text won't be exact. If a phrase can't be found in the transcript, stop and tell me which.
3. scripts/eval_wake.py: `python -m scripts.eval_wake practice [--auto] [--runs 3] [--model <id>]`. For each run: build a meeting in MemoryStore from the config (--auto drops the rules to test auto mode), run MeetingRunner with TranscriptFileSource(speed=0), the real AiChecker (real Bedrock) and the LoggingDispatcher. Then score:
   - A must_wake moment is CAUGHT if an alert (level notify or call) has at_s within 45 meeting-seconds after the end_s of the line matching its phrase. Record whether the level matched.
   - A must_not_wake phrase is a FALSE ALARM if any alert's quote fuzzy-matches its line.
   - Any other alert is EXTRA.
   Print a table per run and a total: caught x/4, level correct x/4, false alarms, extras, number of Bedrock calls, total input/output tokens (from the Converse usage field) and an estimated cost (read prices from constants at the top of the file; leave a comment that the prices are approximate and must be checked on the Bedrock pricing page).
   Exit code 0 only if every run catches 4/4 with 0 false alarms.
4. Run it: `python -m scripts.eval_wake practice --runs 3`, then with `--auto --runs 2`.
5. If it fails, improve the system prompt in app/engine/ai_check.py and/or the name-check cues (not the expected file, not the scoring). Change one thing at a time, re-run, and keep a short log in docs/eval-log.md: date, change, result. Stop after 6 iterations, even if it isn't perfect, and report the best result.

Run pytest and ruff at the end.
```

**Check:** `eval_wake practice --runs 3` catches 4/4 with 0 false alarms on all three runs. Auto mode should catch at least the update, deadline and task moments.

If it's stuck below 4/4 after 6 tries, paste this in a new conversation:

```text
Read AGENTS.md and docs/eval-log.md. The wake engine still misses moments on the practice fixture. Run `python -m scripts.eval_wake practice --runs 3`, print the exact transcript window and the model's tool output for every missed or false moment, explain why each failed, and propose the single best change. Apply it, re-run, and log the result in docs/eval-log.md.
```

### 1.7b If 1.7 stopped below 4/4

```text
Read AGENTS.md again: it changed. One AI check now returns a list of decisions, and Bedrock calls use temperature 0. Read docs/eval-log.md for the last six iterations.

Three changes, then re-evaluate:

1. Several wake-ups per check. Change the report_decision tool to report_decisions {decisions: [ {wake, level, rule, reason, quote} ], max 3 items, empty list when nothing matters}. Update the system prompt: "Report every new line that meets a rule, one decision per distinct moment; an empty list is the normal answer." AiChecker.check returns list[WakeDecision]; each item gets the quote validation. MeetingRunner passes each item through NoiseGate in order and stores/dispatches each admitted one. Update tests.

2. Deterministic calls: make sure every Converse call sends inferenceConfig temperature 0 (and maxTokens big enough for 3 decisions). Check the current code and fix it if not.

3. Honest level scoring in scripts/eval_wake.py: judge "level correct" on the level the AI decided BEFORE NoiseGate. Report NoiseGate changes separately as "downgraded by cooldown" (that's intended behaviour: the user was already woken). Keep the one-alert-per-moment assignment rule (quote first, then time).

Then, before any further prompt tuning, print for every missed moment in the next eval: the exact transcript window sent, the raw tool output, and what NoiseGate did. Explain each miss in one line.

Run the evals with both models and compare:
- `python -m scripts.eval_wake practice --runs 3` and `--auto --runs 2` (Nova Lite, the default)
- the same two commands with `--model apac.amazon.nova-pro-v1:0`
Print a comparison table: model, mode, caught, level correct (pre-gate), false alarms, extras, cost per run, and the projected cost per hour of meeting (checks every 15 s).

Pass bar: custom rules 4/4 caught with 0 false alarms on all 3 runs; auto mode catches update, deadline and task on both runs. Recommend the cheapest model that passes and set it as the default BEDROCK_FAST_MODEL_ID in config.py and .env.example (and tell me to update api/.env). If neither passes, make at most 3 more prompt changes, one at a time, logging each in docs/eval-log.md, then report.

Run pytest and ruff at the end. Don't commit.
```

**Check:** the comparison table shows a model that passes the bar, and `docs/eval-log.md` explains every remaining miss.

---

## 1.8 Alerts: Polly voice and web push

**You do first:**

1. In `web/`, run `npx web-push generate-vapid-keys` and put the keys in `api/.env` as `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY`; set `VAPID_SUBJECT=mailto:<any email you control>`.

```text
Read AGENTS.md.

Task: deliver alerts. There are no phone calls in this project (Amazon Connect is not used). If config.py, .env.example or infra/template.yaml mention CONNECT_* settings or connect: permissions from earlier steps, remove them.

1. app/alerts/polly.py: synthesize(text) -> bytes (MP3, neural engine, voice settings.POLLY_VOICE_ID; if that call fails, fall back once to the standard engine with voice "Raveena" (en-IN) and log it; Kajal has no standard-engine version). save_alert_audio(meeting_id, alert_id, text) uploads to s3://<bucket>/alerts/<meeting_id>/<alert_id>.mp3 and returns the key. presigned_audio_url(key) for 1 hour.
2. app/alerts/webpush.py: send_push(subscription, payload: dict) with pywebpush (TTL 300, urgency "high"). On 404/410 from the push service, return "gone" so the caller removes that subscription.
3. app/alerts/dispatcher.py: AlertDispatcher implementing the Dispatcher Protocol from 1.6. dispatch(meeting, alert):
   - message = f"{meeting.display_name}, {alert.reason} Join now." (one short sentence + "Join now.")
   - Always: Polly MP3 saved to S3 (key stored on the alert as audio_key); web push to all of the user's subscriptions with payload {title: "Rajai Mode: you're needed", body: alert.reason, url: f"{WEB_BASE_URL}/alerts/{meeting_id}/{alert_id}", alert_id, meeting_id, level}; remove "gone" subscriptions.
   - Level "call" means "wake me loudly": set urgent: true in the push payload so the alert page and notification use the alarm; "notify" sets urgent: false.
   - Store the delivery results on the alert (push_sent count, failures). One failed subscription must not stop the others.
   Wire AlertDispatcher into the start route instead of LoggingDispatcher (keep LoggingDispatcher for evals and tests).
4. Route GET /meetings/{id}/alerts/{alert_id}: the alert plus meeting_url, display_name and a presigned audio_url.
5. scripts/test_push.py: sends a test push to every saved subscription and prints results.
6. Tests: dispatcher with fakes (urgent only for level call; one failing subscription doesn't block the others; gone subscriptions are removed; results stored on the alert).

Run pytest and ruff.
```

**Check:**

- `pytest` is green; no file mentions Amazon Connect.
- `test_push` is checked after 1.9.

---

## 1.9 Minimal web: push sign-up and alert page

**You do first:** in `web/`, create `web/.env.local` with `BACKEND_URL=http://localhost:8000` and `API_KEY=<same as api/.env>`.

```text
Read AGENTS.md.

Task: the smallest web app that proves web push and the alert page work. Day 3 adds the rest; keep components reusable.

1. web/src/app/api/backend/[...path]/route.ts: a server-side proxy. It forwards GET/POST/PUT/DELETE to `${process.env.BACKEND_URL}/<path>` with the query string and JSON body, adding header X-API-Key from process.env.API_KEY. The API key must never reach the browser. Return the backend's status code and JSON. Only forward these path prefixes: meetings, users, public-config, uploads; anything else → 404.
2. web/public/sw.js: service worker. On "push": show a notification with title/body from the payload, tag = alert_id, data.url = payload.url. When payload.urgent is true (a "call"-level alert): requireInteraction: true, renotify: true, vibrate [800, 200, 800, 200, 800, 200, 800]; otherwise a normal notification with vibrate [300]. On "notificationclick": focus an open tab with that URL or open it.
3. web/public/manifest.webmanifest + icons (simple generated PNGs 192 and 512, a dark blue square with a white crescent moon) so the site can be added to an iPhone home screen. Link it in the root layout with theme color.
4. /settings page (client component): a button "Turn on alerts on this device" that registers sw.js, asks for notification permission, subscribes with the VAPID public key from /api/backend/public-config (convert base64url to Uint8Array), and POSTs the subscription to /api/backend/users/me/push-subscriptions. Show clear states: unsupported browser, permission denied, subscribed. Note under the button: "On iPhone, add this site to your Home Screen first, then open it from there."
5. /alerts/[meetingId]/[alertId] page: fetch the alert through the proxy. Show: a big heading "You're needed", the reason, the quote in a block quote, the time, a large "Join meeting" button (opens meeting_url in a new tab; hidden when the meeting has no URL, as in replay), a "Play voice message" button that plays audio_url and loops a short alarm sound (generate the beep with the Web Audio API, no audio files) until the user taps "Stop alarm". Browsers block autoplay with sound, so start sound only after a tap. Leave placeholders for the day-3 buttons ("I'm in", thumbs) as TODO comments only.
6. Keep styling simple: Tailwind, dark background, large touch targets, readable on a phone.

Run `npm run lint` and `npm run build` and fix until green.
```

**Check:**

1. Run the API and `npm run dev`. Open http://localhost:3000/settings in desktop Chrome, turn on alerts, allow notifications.
2. Run `python -m scripts.test_push` → a desktop notification appears; clicking it opens the alert URL.
3. Run a replay meeting at `speed=10` (as in 1.6 Check) → notifications arrive for each alert; the alert page shows the quote, the Join button and the voice message.
4. Phone push is tested on day 3, once the site is on Amplify with HTTPS.

---

## Day 1 go/no-go

- [ ] `eval_wake practice --runs 3`: 4/4 caught, 0 false alarms, every run.
- [ ] Replay meeting → alerts → desktop push → alert page with voice.
- [ ] Everything committed.
