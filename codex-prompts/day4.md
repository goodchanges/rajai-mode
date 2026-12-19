# Day 4, Sun 20 Dec: video and submission

**Goal:** submitted by **8 pm IST**, four hours before the midnight deadline. The video is the only thing judges see, so most of the day goes to it. Codex helps with the write-up and the final audit; the filming is yours.

| Step | What | Time |
| --- | --- | --- |
| 4.1 | Preflight and a clean dashboard (Codex scripts from day 3) | 20 min |
| 4.2 | Record (you) | 3–4 h |
| 4.3 | Write-up (Codex drafts, you edit) | 1 h |
| 4.4 | Edit the video (you) | 2–3 h |
| 4.5 | Final audit (Codex) | 45 min |
| 4.6 | Submit (you) | 30 min |

---

## 4.1 Get ready to record

1. `.\infra\server-start.ps1`, then on the server `update.sh`.
2. `python -m scripts.preflight` → all PASS.
3. `python -m scripts.reset_demo --yes` so the dashboard starts empty.
4. Phone: Do Not Disturb **off**, volume up, notifications for the site allowed.

## 4.2 Record (you)

Shot list (under 3:00 total):

| Time | Shot | What it shows |
| --- | --- | --- |
| 0:00–0:10 | Title card, voice-over | "Otter takes notes. Rajai Mode decides when to wake you." |
| 0:10–0:35 | Cold, dark morning; phone shows a 7 am call with a US team; you stay under the blanket | The problem |
| 0:35–1:05 | Screen: paste the link, upload the selfie, type an unusual custom rule | Plain-language rules |
| 1:05–1:45 | The meeting: "Ayush - AI notetaker" asks to join; the host admits it; small talk; then "Ayush, what's your update?" | Honest bot, real trigger |
| 1:45–2:10 | Phone alarm goes off, the voice explains why; one tap to join; notetaker leaves; thumbs up | The wake-up |
| 2:10–2:35 | Summary page: decisions, your tasks, deadlines | After the meeting |
| 2:35–2:55 | Architecture picture, AWS services named | Built on AWS |
| 2:55–3:00 | Tagline | "Never miss the moment that matters." |

Tips:

- Record the screen at 1080p with OBS; film the phone's alarm and notification with a second phone.
- Do the live meeting take at least twice. Keep the replay-mode take as a backup; if you use it, the "Replay" label stays visible.
- Show the meeting from the host's side too, so judges see the bot's visible name and the admit step. That's your honesty point on camera.

## 4.3 Write-up

```text
Read AGENTS.md, README.md, docs/eval-log.md and deploy/ec2/RUNBOOK.md.

Task: write docs/WRITEUP.md, the hackathon write-up. Facts only from the repo and those docs. Plain English, short sentences, no hype words.

Sections:
1. Inspiration (2–3 sentences: winter mornings, early international calls, missing the one moment that mattered).
2. What it does (one paragraph + the 5-step user flow).
3. How we built it: each AWS service and its job (Amazon Bedrock, Amazon Polly, DynamoDB, S3, EC2, CloudFront, CloudFormation, plus EventBridge Scheduler and SQS only if scheduling was built), and Vexa as the open-source meeting bot self-hosted on AWS. Name the speech-to-text path the live demo really used (faster-whisper on CPU, because Amazon Transcribe was blocked on our account).
4. The wake engine: rules in plain language, name check, AI check every 15 s, quote verification so it can't make up a trigger, noise control, learning from thumbs-down. Include the eval result (caught x/4, false alarms).
5. Honest by design: visible labelled bot, host admits it, never speaks or acts for the user, no cloned face or voice.
6. Challenges we ran into (pull real ones from docs/eval-log.md and the RUNBOOK: e.g. speech-to-text misspelling names, Amazon Connect not being available on our account (so we switched to push alarms), getting the bot admitted).
7. What's next (3 bullets, realistic).
8. Links: repo, video (placeholder).

Then also write a 150-word short version at the top under "Short description", in case the form has a word limit. Show me the word counts of both.
```

Read it, fix anything that isn't true, and add the video link once it's uploaded.

## 4.4 Edit the video (you)

- Cut to the shot list; add captions (many judges watch without sound).
- Check the final length is **under 3:00**.
- Upload (YouTube unlisted or as the rules require). Open the link in a private window to check it plays when logged out.
- Put the link in `README.md` and `docs/WRITEUP.md`.

## 4.5 Final audit

```text
Read AGENTS.md. This is the final check before a public hackathon submission. Do not add features.

1. Secrets: search the whole git history and working tree for AWS keys (AKIA, ASIA), secret keys, "vxa_" tokens, VAPID private keys, private keys (BEGIN ... PRIVATE KEY), and phone numbers in +91 form. Use `git log -p --all` plus a search of tracked files. Report every hit. If anything sensitive was ever committed, stop and tell me (the fix is rotating the key, not just deleting the file).
2. `git ls-files` must not contain any .env file (only .env.example) or any audio file.
3. A LICENSE file exists at the root (MIT unless one is already chosen) and README says which.
4. From a fresh clone in a temp folder: create the venv, install, run pytest; npm ci and npm run build in web/. Report results.
5. README: every command and link works; the demo video link and the write-up link are filled in; no TODO or placeholder text left anywhere in README.md or docs/WRITEUP.md.
6. Remove leftover debug prints, commented-out code blocks and unused files. Don't touch working logic.
7. Print a final checklist with PASS/FAIL for each item above.
```

## 4.6 Submit (by 8 pm IST)

- [ ] Repo is public and the README shows the video link.
- [ ] Video under 3:00, plays logged out.
- [ ] Write-up pasted into the submission form; short version used if there's a word limit.
- [ ] Submission confirmed on the Winter Hacks page; screenshot the confirmation.

**After submitting:**

- Stop the server: `.\infra\server-stop.ps1`. Keep the stack until results are out, in case anyone asks for a live look.
- After results: delete the stack (`infra/README.md` has the command), and delete the `rajai-dev` IAM user's access key.
- Check Billing → Bills.
