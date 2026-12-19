# Day 3, Sat 19 Dec: the product, then freeze

**Goal for tonight:** the whole flow runs live, end to end, twice in a row, from the website on your phone. Feature freeze at 10 pm: after that, bug fixes only.

| Prompt | What it builds | Time |
| --- | --- | --- |
| 3.1 | Meeting summary and the feedback loop | 1 h |
| 3.2 | Selfie upload, dashboard and schedule page | 1.5 h |
| 3.3 | Live meeting page and summary view | 1.5 h |
| 3.4 | Alert page: "I'm in" and thumbs | 45 min |
| 3.5 | Deploy the web app (done on EC2 behind CloudFront; Amplify's new console served it as static files) | 1 h |
| 3.6 | Hardening, preflight and rehearsals | 2 h |
| 3.7 | README and architecture | 1 h |

**Start the server first:** `.\infra\server-start.ps1`.

---

## 3.1 Meeting summary and the feedback loop

```text
Read AGENTS.md.

Task: the after-meeting summary, and make sure thumbs-down feedback reaches the AI check.

1. app/summary.py: summarize(meeting, lines, alerts) -> Summary, using converse_tool with BEDROCK_SUMMARY_MODEL_ID and a tool schema:
   {tldr: string (max 3 sentences),
    decisions: [string],
    tasks_for_you: [{task: string, due: string|null}],
    questions_for_you: [{question: string, asked_by: string|null}],
    deadlines: [{what: string, when: string}],
    highlights: [string]}
   "You" is the meeting's display_name; the system prompt must say to include only items clearly about that person in tasks_for_you and questions_for_you, to copy dates exactly as said, and to return empty lists rather than guessing. Pass the transcript as "[mm:ss] Speaker: text" lines, and list alerts that fired (with level and quote) so the summary mentions them. If the transcript is longer than ~40,000 words, summarize it in parts and merge (write this path but it won't be hit in the demo). An empty transcript gives tldr "Nothing was said while the notetaker was in the meeting." without calling Bedrock.
2. MeetingRunner: at the hook left in 1.6, after the final AI check, generate the summary, store it on the meeting, then set status "ended". A summary failure must not lose the meeting: store summary_error and still set "ended".
3. Route POST /meetings/{id}/summary to regenerate on demand (used if it failed).
4. Feedback loop: make sure MeetingRunner loads the user's recent_thumbs_down at start and passes up to 10 of them to every AiChecker call. Add a test proving a thumbs-down stored before the meeting appears in the AI check input.
5. Tests: summary with a fake converse (shape, empty transcript path, failure path sets summary_error and "ended").

Run pytest and ruff; fix until green. Then run a replay meeting through the local API with STORE=memory (`POST /meetings/{id}/start?speed=10`) and print the stored summary.
```

**Check:** the printed summary lists the login page update request, the payment bug task and the launch date change (30th → 23rd).

---

## 3.2 Selfie upload, dashboard and schedule page

```text
Read AGENTS.md and the existing web/ code (proxy route, settings and alert pages).

Task:
Backend:
1. POST /uploads/selfie {content_type}: allow image/jpeg, image/png, image/webp only. Return an S3 presigned POST (generate_presigned_post) for key selfies/demo/<uuid>.<ext> with conditions: content-length-range 1 byte to 5 MB and the exact Content-Type. Returns {url, fields, key}.
2. Meetings accept selfie_key (must start with "selfies/demo/"). GET /meetings/{id} and the alert route include selfie_url (presigned GET, 1 hour) when set.
3. Tests for both.

Web (all calls through /api/backend):
4. A shared layout: top bar with "Rajai Mode", links Dashboard, New meeting, Settings. Dark, calm design; large touch targets; works at 375 px wide.
5. / (Dashboard): meetings newest first, each with title (platform name + start time in the browser's time zone), a status chip (Scheduled, Joining, Waiting to be admitted, Live, Ended, Failed, Cancelled; "Waiting to be admitted" comes from vexa_status awaiting_admission), alert count, and a link to the meeting page. An empty state with a "Schedule your first meeting" button.
6. /new (Schedule a meeting), a client form:
   - Meeting link (required) and passcode (optional). Show the detected platform (Teams, Zoom, Google Meet) under the field, or an error for other links. For Google Meet links add a hint: "Meet only lets the notetaker in when the meeting is hosted from a work or school account."
   - When: "Join now" (the default). Show a date-time picker for "Later" (local time; send ISO 8601 with the browser's offset) ONLY if the backend supports scheduling (check whether api/app/scheduler.py exists and POST /meetings schedules a join); otherwise leave it out. "Join now" creates the meeting and then calls POST /meetings/{id}/start.
   - Your name and nicknames (comma separated). Under it, live preview text: The bot will join as "<name> - AI notetaker".
   - Optional selfie upload (presigned POST), with a preview card exactly like the one people will see on the dashboard: the photo with a banner across the bottom "<name>'s AI notetaker · away, will be alerted if needed". Add a note: "Your photo is shown on your dashboard and alerts. The bot itself joins with its name only."
   - Wake rules: a list of rows, each a text box and a level select (Call me / Notify me / Summary only), "Add rule" (max 10), remove buttons, and 3 example chips that add a row when tapped: "Call me if anyone asks for my update", "Notify me if the client talks about budget", "Call me if a deadline changes". If there are no rules, show: "No rules: I'll wake you for anything you'd regret missing."
   - Submit → POST /meetings → go to the meeting page. Show backend validation errors next to the right fields.
7. Run npm run lint and npm run build; run pytest; fix until green.
8. Deploy the backend (it now also has the 3.1 summary code): tell me when to push, then start the server with infra/server-start.ps1, run deploy/ec2/update.sh through SSM, check https://d8ng0e1f9ivws.cloudfront.net/health, and leave the server RUNNING for my check. Don't commit.
```

**Check:** locally (`npm run dev`, with `BACKEND_URL` in `web/.env.local` pointing at the server's CloudFront URL and the server running), create a meeting with a selfie and two rules using a Teams link, "Join now". It appears on the dashboard, the bot asks to join, and the meeting page opens. Stop it from the meeting page afterwards.

---

## 3.3 Live meeting page and summary view

```text
Read AGENTS.md and the existing web/ code.

Task: /meetings/[id], the page the user (and the demo video) watches.

1. Header: platform, start time, status chip, the bot name, and the selfie card from 3.2 if there is one.
2. While joining: "Your notetaker is joining…"; when vexa_status is awaiting_admission: "Waiting for the host to let 'Ayush - AI notetaker' in." When failed: the stored error in plain words and a "Try again" button (POST /meetings/{id}/start).
3. While live: a transcript panel that polls GET /meetings/{id}/transcript?after_seq=<last> every 2 s and appends lines (speaker, mm:ss, text), auto-scrolling unless the user scrolled up; an alerts column polling every 3 s, newest first, each card with level (Call / Notify / Summary), reason, quote, time, and a link to the alert page. Highlight new alert cards for 5 s. Buttons: "I'm in" (POST im-in) and "Stop notetaker" (POST stop) with a confirm.
4. When ended: the summary in sections (TL;DR, Tasks for you, Questions for you, Deadlines, Decisions, Highlights), hiding empty ones; "Regenerate summary" if summary_error; the full transcript collapsed under "Full transcript".
5. Stop polling when the tab is hidden and resume when visible. Handle network errors with a small "Reconnecting…" banner, never a blank page.
6. For replay meetings, show a small label "Replay" next to the status so the video never passes replay off as live.

Run npm run lint and npm run build; fix until green.
```

**Check:** start a replay meeting at `speed=3` locally and watch the page: lines stream in, alert cards appear at the scripted moments, the summary shows at the end.

---

## 3.4 Alert page: "I'm in" and thumbs

```text
Read AGENTS.md and web/src/app/alerts/.

Task: finish the alert page.
1. Replace the TODOs: an "I'm in" button (POST /meetings/{id}/im-in; then show "Your notetaker has left. Good luck!") placed right under "Join meeting"; tapping "Join meeting" also asks "Did you join?" with a one-tap "Yes, I'm in".
2. "Was this worth waking you?" with thumbs-up and thumbs-down buttons → POST feedback; show "Thanks, I'll learn from this." and disable both.
3. Show the selfie card if present, and a small line: "Alert from your AI notetaker in <platform>, <time>".
4. Make sure the page works when opened cold from a notification on a phone: loading state, then content; errors in plain words.

Backend: add a test that im-in twice is harmless.
Run npm run lint, npm run build and pytest; fix until green.
```

**Check:** open an alert from a replay meeting, tap thumbs-down, and confirm the user's `recent_thumbs_down` grew (`GET /users/me`).

---

## 3.5 Deploy the web app on AWS Amplify

**You do first:** commit and push to GitHub.

```text
Read AGENTS.md and web/.

Task: prepare web/ for AWS Amplify Hosting (SSR, Next.js) from a monorepo, and write the exact console steps.

1. Root amplify.yml for a monorepo with appRoot web: npm ci in preBuild; in build, write the server-side env vars into web/.env.production before `npm run build` (Amplify SSR only sees runtime env vars that are written into .env.production at build time): `env | grep -e BACKEND_URL -e API_KEY >> .env.production`; artifacts baseDirectory .next with files '**/*'; cache node_modules and .next/cache. Check this against the current Amplify documentation for Next.js SSR monorepos and note the doc page you used in a comment.
2. Make sure nothing in web/ uses NEXT_PUBLIC_ for the API key or backend URL, and the proxy route is the only place they're read.
2b. Check which Next.js major version web/ uses against the Next.js versions Amplify Hosting supports (Amplify docs). If ours is newer than Amplify supports, pin next, react, react-dom and eslint-config-next to the newest supported versions, reinstall, and make sure lint and build still pass.
3. docs/amplify-setup.md with numbered console steps: Amplify → Create new app → GitHub → repo and branch main → tick "My app is a monorepo", root "web" → check the detected build settings use amplify.yml → Advanced: env vars BACKEND_URL = the CloudFront ApiUrl, API_KEY = the backend key, AMPLIFY_MONOREPO_APP_ROOT = web → Deploy. Then: copy the https://main.<id>.amplifyapp.com URL.
4. infra/update-web-origin.ps1 <amplify url>: redeploys the stack with WebOrigins = "http://localhost:3000,<amplify url>" (keeping every other parameter's current value) so selfie uploads work from the deployed site.
5. In RUNBOOK.md: after Amplify is live, set WEB_BASE_URL=<amplify url> in /opt/rajai/api/.env on the server and run update.sh (alert links in pushes use it).

Run npm run build to be sure it still builds. Report the steps I need to do by hand. Don't commit.

Then WAIT for me to send the Amplify URL. When I do: run infra/update-web-origin.ps1 with it; set WEB_BASE_URL=<amplify url> in /opt/rajai/api/.env on the server through SSM (edit in place with sed, never print the file) and restart the api with deploy/ec2/update.sh; check /health through CloudFront. Leave the server running.
```

**You do:** follow `docs/amplify-setup.md`, run `infra/update-web-origin.ps1`, and update `WEB_BASE_URL` on the server.

**Check (phone):**

- Android: open the Amplify URL in Chrome → Settings → "Turn on alerts" → allow.
- iPhone: open it in Safari → Share → Add to Home Screen → open it from the home screen → Settings → "Turn on alerts" → allow.
- From your PC run `python -m scripts.test_push` against the server (or start a replay meeting on the server); the phone shows the notification, and tapping it opens the alert page.

---

## 3.6 Hardening, preflight and rehearsals

```text
Read AGENTS.md and the whole codebase.

Task: make the demo path hard to break.

1. scripts/preflight.py (run from my PC with API_URL and API_KEY): checks and prints PASS/FAIL with a one-line fix hint for each: API /health through CloudFront; Vexa reachable from the API (add GET /health/deep on the backend that checks Vexa /bots/status, a DynamoDB read, an S3 head-bucket, and a 1-token Bedrock call to the fast model; it requires the API key); at least one push subscription saved; the web app answers at its CloudFront WebUrl (stack output) with / and /sw.js returning 200; and only if api/app/scheduler.py exists, RUN_SCHEDULER_POLLER true on the server (report it in /health/deep). Exit non-zero on any FAIL.
2. scripts/reset_demo.py --yes: deletes all meetings, transcript lines and alerts for user "demo" (never the user record or push subscriptions), so the video starts from a clean dashboard. Without --yes it only prints what it would delete.
3. Review the code for these failure modes and fix each, with a test where possible:
   - Bot never admitted: after 10 minutes in awaiting_admission, stop the bot, set status failed with "The host didn't let the notetaker in."
   - Vexa returns errors mid-meeting: the source retries with backoff for up to 60 s before giving up, and logs clearly.
   - Bedrock throttling or timeout during a check: skip that check, log, and retry at the next tick; never crash the runner.
   - The server restarts mid-meeting: on startup, meetings stuck in "joining" or "live" for more than 2 minutes are marked "failed" with "The server restarted." (no auto-resume).
   - Starting twice (double tap, or a duplicate SQS delivery if scheduling exists): starting is idempotent.
   - Time zones: the UI shows local time; the API stores UTC; check one IST example end to end in a test.
4. Make sure logs on the server show, per meeting: bot requested, status changes, each AI check (decision + latency, no transcript text), each alert and its delivery results.

Run pytest, ruff, npm run lint and npm run build; fix until green. List anything you found but did not fix.
```

**You do: two full rehearsals** (tell Codex to deploy with `update.sh` through SSM first, after you push):

1. `python -m scripts.preflight` → all PASS.
2. From your phone, open the web app (the web app URL (WebUrl output of the rajai-mode stack)) and create a Teams meeting in Rajai Mode with the four practice rules and your selfie ("Join now", or 5 minutes ahead if scheduling was built).
3. Your friend hosts, admits the bot, and says the trigger lines.
4. The push and alarm arrive on your phone for each; open the alert, tap "Join meeting", then "I'm in", rate it.
5. After it ends, the meeting page shows the summary.

Both rehearsals must work start to finish. Write down anything odd and fix it with the "When something fails" prompt from the README.

---

## 3.7 README and architecture

```text
Read AGENTS.md, the whole repo, docs/eval-log.md, deploy/ec2/RUNBOOK.md and docs/web-hosting.md.

Task: write the README judges will read. Facts only from the repo; don't claim anything that isn't built.

Sections:
1. Rajai Mode: the pitch line, a 3-sentence description, and a placeholder line for the demo video link.
2. The problem (winter mornings, early calls with US or EU teams, flu, fog delays, power cuts) in 3 sentences.
3. How it works, as the user sees it: schedule → write rules → sleep → get woken only if needed → join with one tap → summary.
4. Honest by design: the bot always joins as "<Name> - AI notetaker"; the host must let it in, so everyone sees it; it never speaks or acts for the user; no cloned face or voice.
5. Architecture: a Mermaid diagram (flowchart LR) with Phone/browser → CloudFront → Next.js web app on EC2 → FastAPI on EC2 (same server); include EventBridge Scheduler → SQS → FastAPI ONLY if api/app/scheduler.py exists and is wired up; FastAPI → Vexa bot → Microsoft Teams (tested; Zoom and Meet are supported by Vexa but untested or blocked, say which); Vexa → speech-to-text (faster-whisper on CPU on the same EC2 server, or the fallback actually used, per RUNBOOK); FastAPI → Bedrock (wake check, summary); FastAPI → Polly → S3; FastAPI → Web Push → phone; FastAPI ↔ DynamoDB. Then a table: each AWS service, and what it does here.
6. The wake engine: name check, 15-second AI check with plain-language rules, quote verification, noise control, feedback. Include the latest eval result from docs/eval-log.md (caught x/4, false alarms).
7. Run it yourself: prerequisites, CloudFormation deploy, server setup (link RUNBOOK), web hosting (link docs/web-hosting.md), local dev.
8. Limits, stated plainly: the host must admit the bot; Vexa can't show a photo tile or post chat; wake-ups are push notifications with an alarm, not phone calls; English meetings tested; tested on Microsoft Teams (Google Meet meetings hosted by personal Gmail accounts block signed-out bots); runs on one small CPU server, so one bot at a time; one demo user, no sign-in; if scheduling isn't built, the bot is sent with "Join now".
9. Built with: list. Licence: the repo's licence.

Also export the Mermaid diagram as docs/architecture.svg if `npx @mermaid-js/mermaid-cli` works; if not, say so and I'll screenshot it from GitHub.
```

**Check:** read the README on GitHub on your phone. Every claim is true for what you built.

---

## Day 3 go/no-go (10 pm)

- [ ] Two full live rehearsals worked, start to finish, from the phone.
- [ ] Preflight all PASS.
- [ ] README is true and complete.
- [ ] **Feature freeze.** From now on, bug fixes only.
- [ ] If the live run didn't work twice: the demo records the wake-up part in replay mode (labelled "Replay" on screen) and uses the live bot only for the joining shots, and the write-up says so.
- [ ] Server stopped; everything committed and pushed.
