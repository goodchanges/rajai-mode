# Day 2, Fri 18 Dec: the live bot on AWS

**Goal for tonight:** a bot scheduled for a later time joins a Google Meet on its own as "Ayush (AI notetaker)", and its transcript reaches the wake engine, which fires alerts.

| Prompt | What it builds | Time |
| --- | --- | --- |
| 2.1 | EC2 server and CloudFront in the template | 45 min |
| 2.2 | Server setup script and Vexa install (you run it) | 1.5 h |
| 2.3 | Speech-to-text adapter: Vexa → Amazon Transcribe | 2–3 h (time-boxed) |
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

1. Parameters: DeployServer ("true"/"false", default "false"); InstanceType (default t3.xlarge); CloudFrontPrefixListId (String, default ""); ApiOriginDomain (String, default "").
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
   curl -s -X POST http://127.0.0.1:18056/bots -H "X-API-Key: $VEXA_API_KEY" -H "Content-Type: application/json" -d '{"meeting_url":"https://meet.google.com/xxx-xxxx-xxx","bot_name":"Ayush (AI notetaker)","transcribe_enabled":false}'
   Then admit the bot in Meet, check `curl -s http://127.0.0.1:18056/bots/status -H "X-API-Key: $VEXA_API_KEY" | jq`, and stop it with `curl -s -X DELETE http://127.0.0.1:18056/bots/google_meet/xxx-xxxx-xxx -H "X-API-Key: $VEXA_API_KEY"`.
   Verify every path and field above against the Vexa repo's docs before writing them; correct them if the repo says otherwise.
6. Troubleshooting: `docker ps`, `docker compose logs` in /opt/vexa (with the right compose file), what to do if the bot sits in awaiting_admission (admit it in Meet), and how to see a bot container's logs.

To check the Vexa facts, clone https://github.com/Vexa-ai/vexa into vendor/vexa locally (add vendor/ to .gitignore) and read its README, Makefile, .env.example and docs. Quote the file you took each fact from in a comment in RUNBOOK.md.
```

**You do:** commit and push, then in the Session Manager terminal follow `RUNBOOK.md` steps 1–5 (step 1 clones the repo to `/opt/rajai` and runs `setup.sh`).

**Check:** the bot appears in your Meet as **Ayush (AI notetaker)**, you admit it, the status shows it active, and the DELETE makes it leave. This proves joining works before speech-to-text is in.

---

## 2.3 Speech-to-text adapter (time-boxed: stop at 3 hours)

**You do first:** nothing.

```text
Read AGENTS.md. vendor/vexa holds the Vexa source (git-ignored).

Task: stt-adapter/, a small service that lets Vexa use Amazon Transcribe. Vexa sends audio to an OpenAI-compatible POST /v1/audio/transcriptions endpoint (TRANSCRIPTION_SERVICE_URL + TRANSCRIPTION_SERVICE_TOKEN in Vexa's .env).

Step 1, research (report before coding): find in vendor/vexa exactly how Vexa calls the transcription service: which component makes the call, the full URL it builds from TRANSCRIPTION_SERVICE_URL, the auth header and format, the multipart fields (file, model, language, response_format, timestamp_granularities, prompt, ...), the audio format and typical chunk length it sends, the timeout it uses, and which response fields it reads (text, segments[].start/end/text, words, language, ...). Quote file paths and line numbers. Also find how deploy/transcription (the bundled service) answers, as the reference response.

Step 2, build stt-adapter/ (Python, FastAPI, its own requirements.txt, Dockerfile based on python:3.12-slim with ffmpeg installed):
- POST /v1/audio/transcriptions that accepts exactly what Vexa sends and checks the token the way Vexa sends it (env STT_TOKEN).
- Decode the upload with ffmpeg to 16 kHz mono s16le PCM, stream it to Amazon Transcribe streaming (amazon-transcribe SDK, language from env TRANSCRIBE_LANGUAGE, default en-IN; if Vexa passes a language like "en", still use TRANSCRIBE_LANGUAGE), pacing chunks at STT_PACE x real time (env, default 1.0). Collect final results only.
- Answer in exactly the shape Vexa parses (match the reference service's response), with segment times relative to the start of the uploaded chunk and the language Vexa expects.
- GET /health.
- Log per request: audio seconds, processing seconds, characters returned. Never log the text at INFO.
- Tests: the response shape against a fixture from step 1; auth rejects a wrong token; a fake Transcribe client.

Step 3, a local benchmark script stt-adapter/bench.py: sends fixtures/practice.m4a cut into chunks of Vexa's typical length (from step 1) to the running adapter, with STT_PACE values 1, 2 and 4, and prints for each: errors, average latency per chunk, and the text of the chunk containing "login page". Run the adapter locally and run the bench. Recommend the fastest STT_PACE that gives no errors and correct text.

Step 4: add the adapter to deploy/ec2/docker-compose.yml (create it if missing) as service stt-adapter with network_mode host, listening on 0.0.0.0:18300, env_file /opt/rajai/stt-adapter/.env, restart unless-stopped. Add stt-adapter/.env.example. In deploy/ec2/RUNBOOK.md, add the steps to: start it, find the Docker network gateway address that the Vexa component from step 1 can reach the host at (`docker network inspect <vexa network> | jq '.[0].IPAM.Config'`), set TRANSCRIPTION_SERVICE_URL=http://<gateway>:18300 and TRANSCRIPTION_SERVICE_TOKEN=<STT_TOKEN> in /opt/vexa/.env, restart Vexa, and prove reachability with `docker exec <that container> curl -s http://<gateway>:18300/health` (or python/wget if curl is missing in that image).

Run all tests. Report the research findings, bench results and anything you're unsure about.
```

**You do:** on the server, follow the new RUNBOOK steps. Then join a bot with speech-to-text on (drop `"transcribe_enabled":false` from the 2.2 test), talk for a minute, and fetch `GET /transcripts/google_meet/<id>` on the server. You should see your words.

**If the adapter isn't working after 3 hours:** stop. Use Vexa's bundled transcription instead. Paste:

```text
Read AGENTS.md and vendor/vexa. The Amazon Transcribe adapter is not working in time. Find out whether Vexa's deploy/transcription service can run on CPU on our 4 vCPU / 16 GB server (smallest English-capable faster-whisper model), and write the exact steps to run it next to Vexa and point TRANSCRIPTION_SERVICE_URL at it. If CPU is too slow for live use (more than ~5 s per chunk), say so and give the steps for the hosted option instead (a token from vexa.ai/account), noting that it sends meeting audio to Vexa's servers. Update deploy/ec2/RUNBOOK.md and docs/eval-log.md with the decision.
```

Keep Amazon Transcribe in replay mode either way, and say in the write-up which path the live demo used.

---

## 2.4 Vexa client and the live source

**You do first:** nothing.

```text
Read AGENTS.md. vendor/vexa holds the Vexa source.

Task: live meetings through Vexa.

1. app/vexa_client.py: an async httpx client (base URL settings.VEXA_API_URL, header X-API-Key settings.VEXA_API_KEY, 15 s timeout) with:
   - request_bot(meeting_url, passcode, bot_name, language=None) → returns (platform, native_meeting_id, raw response). Send meeting_url (Vexa parses it), passcode only if set, bot_name, and automatic_leave.max_time_left_alone = 120000. Handle 409 (a bot is already in this meeting: treat as success and reuse it), 403/429 (concurrency limit: clear error), 503 (speech-to-text not configured: clear error), 422 (show Vexa's message).
   - get_transcript(platform, native_meeting_id) → list of segments.
   - get_meeting_status(platform, native_meeting_id) → one of Vexa's status strings. Find the right endpoint in vendor/vexa docs/source (do not guess).
   - stop_bot(platform, native_meeting_id).
   Verify every path, field and status value against vendor/vexa and cite the files in comments.
2. app/sources/vexa_live.py: VexaLiveSource(meeting, vexa_client, poll_s=2.0). lines() polls the transcript every poll_s; yields each segment once, only when completed is true, ordered by start; dedupes by segment_id (fall back to start+text if there's no id); maps to TranscriptLine (start_s=start, end_s=end, speaker or "Speaker 1"). Every 5 s it also checks the meeting status and stores it on our meeting as vexa_status (so the UI can show "Waiting to be admitted"). It ends when status is completed or failed, or when stop() is called, after one last transcript fetch.
3. Route POST /meetings/{id}/start for source_kind "live": set status "joining", request the bot with bot_name taken from the stored meeting (always "<display_name> (AI notetaker)"), store platform and native_meeting_id, then run MeetingRunner with VexaLiveSource. If request_bot fails, set status "failed" with the error message stored on the meeting, and return 502 with the message.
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

**You do first:** nothing.

```text
Read AGENTS.md, deploy/ec2/RUNBOOK.md and deploy/ec2/docker-compose.yml.

Task: run our API on the server next to Vexa, behind CloudFront.

1. api/Dockerfile: python:3.12-slim, install ffmpeg, a non-root user, pip install -r requirements.txt, copy app/ and scripts/, CMD uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips="*". Add api/.dockerignore (.venv, tests caches, .env).
2. deploy/ec2/docker-compose.yml: add service api (build context ../../api, network_mode host so it can reach Vexa at 127.0.0.1:18056, env_file /opt/rajai/api/.env, volume /opt/rajai/fixtures:/app/fixtures:ro, restart unless-stopped, a healthcheck on /health).
   Make sure the api's fixtures path works both locally (repo-root fixtures/) and in the container (/app/fixtures): add a FIXTURES_DIR setting with the right default and use it everywhere.
3. deploy/ec2/update.sh: git pull in /opt/rajai, `docker compose -f deploy/ec2/docker-compose.yml up -d --build`, then curl http://127.0.0.1:8000/health and print the result.
4. RUNBOOK.md: a section "Our services" with: create /opt/rajai/api/.env from .env.example (list exactly which values differ on the server: STORE=dynamo, RUN_SCHEDULER_POLLER=true, VEXA_API_URL=http://127.0.0.1:18056, VEXA_API_KEY, WEB_BASE_URL (the Amplify URL from day 3; localhost for now), all the table/bucket/queue values, VAPID values; and that AWS credentials come from the instance role, so no AWS keys go in this file), run update.sh, and test from my PC through CloudFront: `Invoke-RestMethod https://<ApiUrl>/health`.
5. scripts/live_smoke.py: run from my PC against ApiUrl with my API key: creates a live meeting for a Meet URL passed as an argument, starting 3 minutes from now (IST), with the four practice rules and display_name from fixtures/practice.config.json; then every 5 s prints status, vexa_status, the newest transcript lines and any new alerts, until the meeting ends or Ctrl+C. Settings via args/env: API_URL, API_KEY.

Run the tests, build the Docker image locally only if Docker is available (it may not be on my PC; then say so), and report.
```

**You do (on the server):** follow the RUNBOOK's "Our services" section, then from your PC:

```powershell
Invoke-RestMethod https://<ApiUrl>/health
```

Then the **end-to-end test** with your friend:

1. Create a Google Meet. Run `python -m scripts.live_smoke https://meet.google.com/<id>` from `api/` with `API_URL` and `API_KEY` set.
2. About 2 minutes later (start minus 60 s), "Ayush (AI notetaker)" asks to join. Admit it.
3. Your friend says the four trigger lines from the day-1 script, spaced a minute apart.
4. Watch alerts appear in the smoke output; your phone gets a push for each (after day 3's phone setup; until then, desktop Chrome).
5. Leave the meeting; the bot leaves within ~2 minutes and the status becomes `ended`.

Then try one **Zoom** link and one **Teams** link with `POST /meetings` + "join now". Note what happens; the demo only needs Meet. (Zoom joins through the web client; the host may need to allow it.)

Finally stop the server: `.\infra\server-stop.ps1`.

---

## Day 2 go/no-go

- [ ] A meeting scheduled 3 minutes ahead got its bot on time, labelled "Ayush (AI notetaker)".
- [ ] Live transcript arrived, and the trigger lines fired alerts.
- [ ] You know which speech-to-text path the live bot uses (Transcribe adapter, or the fallback).
- [ ] Zoom and Teams results written down.
- [ ] Server stopped; everything committed and pushed.
