# Day 2, Fri 18 Dec: the live bot on AWS

**Goal for tonight:** a bot scheduled for a later time joins a Teams meeting (Google Meet blocks signed-out bots from personal-account meetings) on its own as "Ayush - AI notetaker", and its transcript reaches the wake engine, which fires alerts.

| Prompt | What it builds | Time |
| --- | --- | --- |
| 2.1 | EC2 server and CloudFront in the template | 45 min |
| 2.2 | Server setup script and Vexa install (you run it) | 1.5 h |
| 2.3 | Speech-to-text for live meetings (faster-whisper on CPU) | 2 h (time-boxed) |
| 2.4 | Vexa client and the live transcript source | 1.5 h |
| 2.5 | Scheduling with EventBridge Scheduler and SQS | 1 h |
| 2.6 | Deploy the API and adapter to the server, end-to-end test | 1.5 h |

**Fallback rule for today:** if Vexa still can't join a Meet by 8 pm, switch to Attendee tonight (ask Codex to adapt `vexa_client.py` to Attendee's API, reading Attendee's repo). If neither works by Saturday noon, use Recall.ai's free credits for the demo recording only, and say so in the write-up.

---

## 2.1 EC2 server and CloudFront

**You do first:** nothing. Codex runs the AWS commands.

```text
Read AGENTS.md and infra/template.yaml.

Task: add the server and HTTPS front door to infra/template.yaml behind parameters, so day-1 resources are untouched.

1. Parameters: DeployServer ("true"/"false", default "false"); InstanceType (default m7i-flex.large: 2 vCPU / 8 GB. The account is on the AWS Free plan, which only allows free-tier instance types; c7i/m7i 2xlarge were rejected); CloudFrontPrefixListId (String, default ""); ApiOriginDomain (String, default "").
2. When DeployServer is "true":
   - Security group: NO port 22. Ingress only TCP 8000 from CloudFrontPrefixListId (SourcePrefixListId). All egress allowed.
   - EC2 instance: Ubuntu 24.04 amd64 AMI via the SSM public parameter /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id (use the {{resolve:ssm:...}} form or an AWS::SSM::Parameter::Value<AWS::EC2::Image::Id> parameter), the instance type parameter, the existing rajai-server-profile, a 60 GB gp3 root volume, IMDSv2 required with HttpPutResponseHopLimit 2 (so containers can get the instance role's credentials), tag Name=rajai-server. Login is through SSM Session Manager only (the role already has AmazonSSMManagedInstanceCore). No key pair.
   - An Elastic IP associated with the instance.
3. When ApiOriginDomain is not empty: a CloudFront distribution with one custom origin (ApiOriginDomain, HTTP only, port 8000, read timeout 60 s), default behavior allowing all HTTP methods, ViewerProtocolPolicy redirect-to-https, the managed cache policy "CachingDisabled" and the managed origin request policy "AllViewerExceptHostHeader". Look up the real IDs of those two managed policies with `aws cloudfront list-cache-policies --type managed` and `aws cloudfront list-origin-request-policies --type managed`; don't trust IDs from memory. PriceClass_200 (includes India). Output ApiUrl = https://<distribution domain>.
4. Outputs: InstanceId, ElasticIp, and ApiUrl (conditional).
5. Write infra/deploy-server.ps1 that does the whole sequence:
   a. Look up the prefix list ID: `aws ec2 describe-managed-prefix-lists --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing --query "PrefixLists[0].PrefixListId" --output text`.
   b. Deploy with DeployServer=true and that prefix list ID. To be safe, pass EVERY parameter explicitly in --parameter-overrides, reading WebOrigins (and any other existing value) from the current stack with `aws cloudformation describe-stacks`, so nothing silently resets.
   c. Read the instance's PublicDnsName with `aws ec2 describe-instances` (after the EIP is associated it must be the ec2-<eip-with-dashes>.ap-southeast-2.compute.amazonaws.com name; check that it contains the EIP with dashes).
   d. Deploy again with ApiOriginDomain set to that name.
   e. Print InstanceId, ElasticIp and ApiUrl.
6. Write infra/server-stop.ps1 and infra/server-start.ps1 (aws ec2 stop-instances / start-instances on the stack's InstanceId, then wait for the state). Elastic IP keeps the address and DNS name across stops.
7. Update infra/README.md.

Validate the template, then run infra/deploy-server.ps1. If a deploy fails, read the stack events, fix and retry. Report the outputs.
```

**Check:**

- EC2 console shows `rajai-server` running. Select it → **Connect** → **Session Manager** → Connect opens a terminal in the browser. (If Session Manager isn't available yet, wait 3–5 minutes after first boot.)
- Note the `ApiUrl` (https://….cloudfront.net). It will answer only after 2.6.

---

## 2.2 Server setup and Vexa install

**You do first:** push the repo to GitHub as a **public** repository (judges need it; there are no secrets in it, because `.env` is git-ignored). Check on github.com that no `.env` file is listed.

```text
Read AGENTS.md (especially "Vexa facts").

Task: write deploy/ec2/setup.sh and deploy/ec2/RUNBOOK.md. I will run them myself in an SSM Session Manager terminal on the Ubuntu 24.04 server (the session user is ssm-user with sudo).

setup.sh (idempotent, `set -euo pipefail`, run with sudo). It lives in our repo, so RUNBOOK step 1 first clones our repo with `sudo git clone <repo URL> /opt/rajai` (git ships with Ubuntu), then runs `sudo bash /opt/rajai/deploy/ec2/setup.sh`.
1. apt update; install ca-certificates curl git make jq ffmpeg python3-venv.
2. Install Docker Engine and the Compose plugin from Docker's official apt repository (not the Ubuntu docker.io package), so the version is >= 26. Print `docker --version` and fail if the major version is < 26.
3. Add the ubuntu and ssm-user users to the docker group.
4. Pull our repo in /opt/rajai, and clone (or pull) Vexa into /opt/vexa. Pin Vexa to the latest 0.12.x release tag if one exists (list tags with `git tag --sort=-v:refname | head`), else the current main commit; print which commit was used and write it to /opt/rajai/deploy/ec2/VEXA_VERSION.
5. Create a 4 GB swap file if none exists.
6. Print the next steps from the RUNBOOK.

RUNBOOK.md: numbered steps with the exact commands and what success looks like:
1. Run setup.sh.
2. Start Vexa: `cd /opt/vexa && sudo make all`. Explain that it prints the URLs and an API key, and where the admin token lives in /opt/vexa/.env (check the repo's .env.example to name the exact variable, ADMIN_TOKEN or similar, and note that its default may be "changeme" or "dev-admin-token").
3. Change the default secrets in /opt/vexa/.env before going further (list the exact variable names from .env.example: ADMIN_TOKEN, INTERNAL_API_SECRET, VEXA_DISPATCH_SIGNING_KEY, NEXTAUTH_SECRET or whatever the file really uses), generate values with `openssl rand -hex 32`, then restart Vexa with the right make target.
4. Mint an API key: `make -s provision-token ADMIN_TOKEN=<token>`; save it as VEXA_API_KEY.
5. A capture-only join test (no speech-to-text yet), with a Google Meet you host:
   curl -s -X POST http://127.0.0.1:18056/bots -H "X-API-Key: $VEXA_API_KEY" -H "Content-Type: application/json" -d '{"meeting_url":"https://meet.google.com/xxx-xxxx-xxx","bot_name":"Ayush - AI notetaker","transcribe_enabled":false}'
   Then admit the bot in Meet, check `curl -s http://127.0.0.1:18056/bots/status -H "X-API-Key: $VEXA_API_KEY" | jq`, and stop it with `curl -s -X DELETE http://127.0.0.1:18056/bots/google_meet/xxx-xxxx-xxx -H "X-API-Key: $VEXA_API_KEY"`.
   Verify every path and field above against the Vexa repo's docs before writing them; correct them if the repo says otherwise.
6. Troubleshooting: `docker ps`, `docker compose logs` in /opt/vexa (with the right compose file), what to do if the bot sits in awaiting_admission (admit it in Meet), and how to see a bot container's logs.

To check the Vexa facts, clone https://github.com/Vexa-ai/vexa into vendor/vexa locally (add vendor/ to .gitignore) and read its README, Makefile, .env.example and docs. Quote the file you took each fact from in a comment in RUNBOOK.md.
```

**You do:** commit and push, then in the Session Manager terminal follow `RUNBOOK.md` steps 1–5 (step 1 clones the repo to `/opt/rajai` and runs `setup.sh`).

**Check:** the bot appears in your Meet as **Ayush - AI notetaker**, you admit it, the status shows it active, and the DELETE makes it leave. This proves joining works before speech-to-text is in.

---

## 2.3 Speech-to-text for live meetings (time-boxed: stop at 2 hours)

Amazon Transcribe is blocked for this account and the GPU quota is 0, so live speech-to-text runs on the server's CPU with faster-whisper.

**You do first:** nothing.

```text
Read AGENTS.md and deploy/ec2/RUNBOOK.md. vendor/vexa holds the Vexa source (git-ignored); make sure it is checked out at the same pinned v0.12.28 commit the RUNBOOK uses.

Task: give Vexa a working speech-to-text service on our CPU-only server. Vexa sends audio to an OpenAI-compatible POST /v1/audio/transcriptions endpoint (TRANSCRIPTION_SERVICE_URL + TRANSCRIPTION_SERVICE_TOKEN in Vexa's .env).

Step 1, research (report before building): in vendor/vexa find (a) exactly how Vexa calls the transcription service: which component makes the call, the URL it builds, the auth header, the multipart fields, the audio format and typical chunk length, the timeout, and which response fields it reads; quote file paths and line numbers; (b) whether deploy/transcription can run on CPU (device and compute-type settings, model choice, image size), and the exact commands to run it.

Step 2, pick ONE path and say why:
- Path A (preferred if it supports CPU): run Vexa's own deploy/transcription on CPU with base.en, int8 (the server has only 2 vCPUs; small.en is too slow there). Write the exact steps into deploy/ec2/RUNBOOK.md.
- Path B: build stt-adapter/ (Python, FastAPI, faster-whisper on CPU, Dockerfile on python:3.12-slim with ffmpeg) answering POST /v1/audio/transcriptions in exactly the shape Vexa parses, checking the token the way Vexa sends it (env STT_TOKEN), model from env WHISPER_MODEL (default base.en), compute type int8, GET /health. Reuse the logic of api/app/stt.py where sensible. Tests: response shape, auth, a fake model. Add it to deploy/ec2/docker-compose.yml as service stt-adapter, network_mode host, port 18300, restart unless-stopped, plus stt-adapter/.env.example.

Step 3, benchmark locally: cut the practice recording into chunks of Vexa's typical length and time the transcription per chunk with small.en and base.en on CPU (with Path A, run the same faster-whisper settings directly). Report seconds per chunk and the text of the chunk with "login page". The server is m7i-flex.large with only 2 vCPUs, likely slower than this laptop: limit faster-whisper to 2 CPU threads (cpu_threads=2) in the benchmark to imitate it, and recommend the model that keeps a chunk under ~3 s with 2 threads (expect base.en; if even base.en is too slow, try tiny.en and report the accuracy on names).

Step 4: in deploy/ec2/RUNBOOK.md add the steps to start the chosen service, find the Docker network gateway address that the calling Vexa component can reach the host at (`docker network inspect <network> | jq '.[0].IPAM.Config'`), set TRANSCRIPTION_SERVICE_URL and TRANSCRIPTION_SERVICE_TOKEN in Vexa's .env (the path AGENTS.md now gives, under deploy/compose/), restart Vexa, and prove reachability with `docker exec <that container> curl -s http://<address>:<port>/health` (or python/wget if curl is missing).

Run all tests. Report the research, the chosen path, the benchmark and anything you're unsure about.
```

**You do:** on the server, follow the new RUNBOOK steps. Then join a bot with speech-to-text on (drop `"transcribe_enabled":false` from the 2.2 test), talk for a minute, and fetch `GET /transcripts/google_meet/<id>` on the server. You should see your words within a few seconds.

**If nothing works after 2 hours:** the last resort is Vexa's hosted transcription (a token from vexa.ai/account). It sends meeting audio to Vexa's servers, so use it only for your own test and demo meetings, and say so in the write-up.

---

## 2.4 Vexa client and the live source

**You do first:** nothing.

```text
Read AGENTS.md. vendor/vexa holds the Vexa source.

First, a fix found in testing: Microsoft Teams refuses the guest name "Ayush (AI notetaker)" (parentheses are not allowed), so the bot sits on the pre-join screen forever. Change Meeting.bot_name in app/models.py to f"{clean_name} - AI notetaker", where clean_name is display_name with every character other than letters, digits, spaces and - ' _ @ . removed (collapse repeated spaces; if nothing is left, use "Someone"). Update the tests that expect the old format, and add one for a display_name with brackets or emoji. Then the task below.

Facts from a real Teams test on our server (19 Dec), build for them:
- Segment start/end are Unix epoch seconds (e.g. 1797660869.124), not meeting-relative. Convert to the meeting clock: start_s = start - t0, where t0 is the start of the first completed segment seen (store t0 on the meeting so a restarted runner keeps the same clock).
- speaker is the real Teams display name ("AYUSH VERMA"); keep it as is.
- base.en heard "Ayush" as "are yous" and "I use", and "30th" as "38th". NameMatcher already handles "I use"; add test cases for "are yous" too, without making it match ordinary phrases like "are you sure". Don't try to fix dates; the AI check reads context.
- Drafts (completed false) are rewritten until final, so only completed segments become TranscriptLines.

Task: live meetings through Vexa.

1. app/vexa_client.py: an async httpx client (base URL settings.VEXA_API_URL, header X-API-Key settings.VEXA_API_KEY, 15 s timeout) with:
   - request_bot(meeting_url, passcode, bot_name, language="en") → returns (platform, native_meeting_id, raw response). Send meeting_url (Vexa parses it), passcode only if set, bot_name, and automatic_leave.max_time_left_alone = 120000. Handle 409 (a bot is already in this meeting: treat as success and reuse it), 403/429 (concurrency limit: clear error), 503 (speech-to-text not configured: clear error), 422 (show Vexa's message).
   - get_transcript(platform, native_meeting_id) → list of segments.
   - get_meeting_status(platform, native_meeting_id) → one of Vexa's status strings. Find the right endpoint in vendor/vexa docs/source (do not guess).
   - stop_bot(platform, native_meeting_id).
   Verify every path, field and status value against vendor/vexa and cite the files in comments.
2. app/sources/vexa_live.py: VexaLiveSource(meeting, vexa_client, poll_s=2.0). lines() polls the transcript every poll_s; yields each segment once, only when completed is true, ordered by start; dedupes by segment_id (fall back to start+text if there's no id); maps to TranscriptLine (start_s and end_s on the meeting clock as described above, speaker or "Speaker 1"). Every 5 s it also checks the meeting status and stores it on our meeting as vexa_status (so the UI can show "Waiting to be admitted"). It ends when status is completed or failed, or when stop() is called, after one last transcript fetch.
3. Route POST /meetings/{id}/start for source_kind "live": set status "joining", request the bot with bot_name taken from the stored meeting (always "<display_name> - AI notetaker"), store platform and native_meeting_id, then run MeetingRunner with VexaLiveSource. If request_bot fails, set status "failed" with the error message stored on the meeting, and return 502 with the message.
4. Route POST /meetings/{id}/im-in: the user joined for real. Call stop_bot, record joined_at, stop the runner (the runner still does its final check and sets "ended"). Idempotent.
5. POST /meetings/{id}/stop for live meetings also calls stop_bot.
6. Tests using httpx.MockTransport for Vexa: request_bot including the 409 path; the source yields only completed segments, once each, in order; it ends on "completed"; im-in stops the bot and ends the runner; the bot_name sent to Vexa is always the server-built one.

Run pytest and ruff; fix until green.
```

**Check:** `pytest` is green. Live testing happens in 2.6.

---

## 2.5 Scheduling

**You do first:** nothing.

```text
Read AGENTS.md.

Task: meetings that start later, using EventBridge Scheduler → SQS → our backend.

1. app/scheduler.py:
   - schedule_meeting(meeting): only if start_at is more than JOIN_EARLY_SECONDS + 30 s in the future. Creates a one-time schedule named "rajai-<meeting_id>" in the default group: ScheduleExpression "at(YYYY-MM-DDTHH:MM:SS)" for start_at minus JOIN_EARLY_SECONDS in UTC, ScheduleExpressionTimezone "UTC", FlexibleTimeWindow {"Mode": "OFF"}, Target {Arn: SCHEDULER_QUEUE_ARN, RoleArn: SCHEDULER_ROLE_ARN, Input: '{"meeting_id": "<id>"}'}, ActionAfterCompletion "DELETE". Store schedule_name on the meeting.
   - cancel_schedule(meeting): delete the schedule, ignoring ResourceNotFoundException.
   - SqsPoller: a background asyncio task that long-polls SCHEDULER_QUEUE_URL (WaitTimeSeconds 20, MaxNumberOfMessages 5, boto3 in a thread). For each message: parse meeting_id; if the meeting's status is "scheduled", start it exactly as POST /meetings/{id}/start does (share one function; don't duplicate logic); then delete the message. If starting raises, leave the message (it comes back after the visibility timeout; after 3 tries it goes to the DLQ). Messages for meetings that are not "scheduled" are deleted and logged.
2. Add setting RUN_SCHEDULER_POLLER (default false). The poller runs in the app lifespan only when it is true and SCHEDULER_QUEUE_URL is set. It will be true on the server only, so a laptop running the API locally never steals schedule messages. Add it to config.py, .env.example and AGENTS.md's env list.
3. POST /meetings: if start_at is null → start right away (same start function) for live meetings; if start_at is soon (within JOIN_EARLY_SECONDS + 30 s) → start right away too; else schedule. DELETE /meetings/{id}: cancel the schedule if any, stop a running runner, set status "cancelled".
4. Tests with moto (scheduler and sqs): a future meeting creates a schedule with the right at() expression in UTC from an IST start_at (e.g. 2026-12-19T07:00:00+05:30 → at(2026-12-19T01:29:00) with JOIN_EARLY_SECONDS=60); a near meeting starts immediately; the poller starts a scheduled meeting and deletes the message; a cancelled meeting's message is deleted without starting; cancel deletes the schedule. If moto doesn't support a call, use a fake client for that test and say so.

Run pytest and ruff; fix until green.
```

**Check:** `pytest` is green. The real test is in 2.6.

---

## 2.6 Deploy to the server and test end to end

**You do first:** nothing. Codex deploys through SSM, as in 2.3.

```text
Read AGENTS.md (it changed: the demo uses Teams, the bot name uses a dash), deploy/ec2/RUNBOOK.md and docs/stt-check.md.

Task: run our API on the server next to Vexa, behind CloudFront, and deploy it yourself through SSM.

1. api/Dockerfile: python:3.12-slim, install ffmpeg, a non-root user, pip install -r requirements.txt, copy app/ and scripts/, CMD uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips="*". Add api/.dockerignore (.venv, caches, .env, tests). faster-whisper is only used by scripts/make_fixture.py; if it makes the image much bigger, move it to a separate requirements file the server doesn't install, and say so.
2. deploy/ec2/docker-compose.yml: service api (build context ../../api, network_mode host so it reaches Vexa at 127.0.0.1:18056, env_file /opt/rajai/api/.env, volume /opt/rajai/fixtures:/app/fixtures:ro, restart unless-stopped, healthcheck on /health). FIXTURES_DIR must work locally (repo-root fixtures/) and in the container (/app/fixtures).
3. deploy/ec2/update.sh: git pull in /opt/rajai, `docker compose -f deploy/ec2/docker-compose.yml up -d --build`, then curl http://127.0.0.1:8000/health.
4. Server env file /opt/rajai/api/.env (mode 600, owner root). Never put secrets in SSM command text, logs or my chat. Do it like this:
   - Build it on my PC from api/.env with these server overrides: STORE=dynamo, RUN_SCHEDULER_POLLER=false (scheduling isn't built yet), VEXA_API_URL=http://127.0.0.1:18056, FIXTURES_DIR=/app/fixtures, WEB_BASE_URL=http://localhost:3000 (changed on day 3), and REMOVE any AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY/AWS_PROFILE lines (the server uses its instance role).
   - Move it with a presigned S3 PUT/GET pair that expires in 5 minutes (upload from my PC, curl the GET URL on the server), then delete the S3 object.
   - On the server, mint a Vexa API key with the RUNBOOK step-4 command and append VEXA_API_KEY=<key> to the file without printing it.
   - Check the instance role (infra/template.yaml) allows everything the API calls: the four DynamoDB tables and the GSI, the S3 bucket, bedrock:InvokeModel/Converse on the apac Nova profiles, polly:SynthesizeSpeech. If something is missing, add it, deploy the stack update and say what you added.
5. Start the server with infra/server-start.ps1, install and run (git pull of /opt/rajai first, so commit and push nothing yourself: tell me to push first if the server needs new files, and wait), then prove from my PC: `Invoke-RestMethod https://d8ng0e1f9ivws.cloudfront.net/health` and an authenticated GET /meetings through CloudFront. Then create a replay meeting through CloudFront (replay_name practice, speed 10) and confirm alerts are stored in DynamoDB, which proves Bedrock and Polly work from the server.
6. scripts/live_smoke.py, run from my PC: `python -m scripts.live_smoke <teams link>` with API_URL and API_KEY from env or args. It creates a live meeting with display_name, nicknames and the four rules from fixtures/practice.config.json, calls /start right away, then every 5 s prints status, vexa_status, new transcript lines and new alerts, until the meeting ends or Ctrl+C (on Ctrl+C it calls /stop). Never print the Teams passcode.
7. RUNBOOK.md: a short "Our services" section with what you did (update.sh, how the env file is made, how to check health).

Leave the server RUNNING at the end (I'll do the live Teams test next) and tell me so. Run pytest and ruff. Don't commit.
```

**You do: the end-to-end test** (about 15 minutes, with Swayam if possible)

1. Push first if Codex asked you to.
2. Turn on alerts in desktop Chrome: run `npm run dev` in `web\`, open http://localhost:3000/settings, click **Turn on alerts**. (Phone alerts come on day 3.)
3. Start a Teams meeting and copy its link from inside the meeting (People → Share invite → Copy meeting link).
4. In `api\`: `$env:API_URL="https://d8ng0e1f9ivws.cloudfront.net"; $env:API_KEY="<your API_KEY>"; python -m scripts.live_smoke "<teams link>"`
5. Admit **Ayush - AI notetaker** within 30 seconds.
6. Swayam (or you) says the four trigger lines from the day-1 script, about a minute apart.
7. Watch the alerts appear in the smoke output and as desktop notifications.
8. Leave the meeting; the bot leaves within about 2 minutes and the status becomes `ended`. Then stop the server: `.\infra\server-stop.ps1`.

---

## Day 2 go/no-go

- [ ] A meeting scheduled 3 minutes ahead got its bot on time, labelled "Ayush - AI notetaker".
- [ ] Live transcript arrived, and the trigger lines fired alerts.
- [ ] You know which speech-to-text path the live bot uses (Vexa's CPU transcription, our stt-adapter, or the hosted fallback).
- [ ] Zoom and Teams results written down.
- [ ] Server stopped; everything committed and pushed.
