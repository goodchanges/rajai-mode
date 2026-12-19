# Rajai Mode

**Never miss the moment that matters when you can't be fully there.**

Rajai Mode sends a clearly labelled AI notetaker into your meeting while you stay under the blanket. Give it a rule like “Call me if anyone asks for my update” and it listens for that moment. You get the reason and a quote when it wakes you, plus a summary when it leaves.

**Demo video:** [watch on YouTube](https://youtu.be/mKM54_Ri1ts) (2:48)

## The problem

On a cold winter morning, an early call with a US or EU team can mean getting up for an hour to answer one question. Flu, fog delays on the way to work, or power cuts can make even listening in difficult. By the time you read the meeting notes, the team may have moved a deadline or assigned you a task without hearing from you.

## How it works

1. **Set up the meeting.** Enable alerts in **Settings**. In **New meeting**, paste the Teams link and enter your name, nicknames and any passcode.
2. **Write your rules.** Try “Notify me if the client talks about budget.” Choose **Call me**, **Notify me** or **Summary only** for each rule, or leave the list empty for automatic checks.
3. **Send the bot.** Tap **Join now**. The meeting page opens while the notetaker waits for the host.
4. **Go back to sleep.** Tap **Going to sleep: arm the alarm** to enter **Bedside mode**. Leave the app open and the screen awake. A call starts a looping alarm. A notification plays a short chime. For either alert, the app checks for a voice message for up to 30 seconds and tries to play it automatically. Summary-only items stay silent. A locked phone can only play its normal push notification sound.
5. **Join when needed.** Check the quote to see what the team needs. On a call alert, tap **Join meeting** to open the link. Once inside, tap **I'm in** to dismiss the notetaker.
6. **Catch up.** Review the summary, decisions, deadlines, tasks and questions for you. Expand the transcript for context.

## Honest by design

The server always names the bot `<Name> - AI notetaker`. In the Teams demo, the host must admit **Ayush - AI notetaker** from the lobby, and everyone sees that name in the meeting. The bot never speaks or acts for you. Your optional selfie appears only in the app, and the spoken alert plays on your device. Rajai Mode never clones a face or voice.

## Architecture

Next.js adds the API key on the server and forwards requests to FastAPI over loopback. The preflight script uses a separate CloudFront endpoint. FastAPI polls Vexa for completed transcript lines every two seconds.

```mermaid
flowchart LR
    accTitle: Rajai Mode meeting and alert flow
    accDescr: Next.js proxies requests to FastAPI on one EC2 host. Vexa joins Teams and transcribes speech on the same CPU. FastAPI checks for wake events with Bedrock, stores state in DynamoDB and sends a push before saving Polly audio in S3.
    Phone["Phone or<br/>browser"] --> WebCDN["CloudFront<br/>WebUrl"]
    WebCDN --> Web
    ApiCDN["CloudFront<br/>ApiUrl"] --> API

    subgraph Host["One EC2 instance · Sydney"]
        Web["Next.js<br/>Web app"] --> API["FastAPI<br/>Wake engine"]
        API --> Vexa["Vexa bot"]
        Vexa --> STT["faster-whisper<br/>CPU · base.en"]
    end

    Vexa --> Teams["Microsoft Teams<br/>Tested live"]
    API --> AI["Bedrock<br/>Wake checks<br/>and summary"]
    API <--> DB[("DynamoDB")]
    API --> Voice["Amazon Polly"] --> Media[("Amazon S3<br/>Alert audio")]
    API --> Push["Web Push"] --> Alert["Phone alert"]

    classDef app fill:#e9e5ff,stroke:#7160bb,color:#241950
    classDef service fill:#e3f2ff,stroke:#4177a6,color:#113b60
    classDef device fill:#d9f5e9,stroke:#3c8670,color:#103e31
    class Web,API,Vexa,STT app
    class WebCDN,ApiCDN,AI,DB,Voice,Media service
    class Phone,Alert,Teams,Push device
    style Host fill:#f7f6ff,stroke:#9185c4,color:#32265c
```

[Open the full-size architecture diagram](docs/architecture.svg) · [CPU transcription checks](docs/stt-check.md)

| AWS service | What it does here |
| --- | --- |
| Amazon CloudFront | Provides HTTPS endpoints for the web app and API. |
| Amazon EC2 | Hosts Next.js, FastAPI, Vexa and its faster-whisper CPU worker on one Sydney instance. |
| Amazon Bedrock | Runs wake checks and writes the summary through the Converse API. Both default to Nova Pro. |
| Amazon Polly | Generates the spoken alert after the API sends the push. |
| Amazon S3 | Stores alert audio and optional selfies. The API signs temporary access URLs. |
| Amazon DynamoDB | Stores meetings, transcripts, alerts, feedback and push subscriptions. |
| AWS CloudFormation | Provisions the infrastructure from [one template](infra/template.yaml). |
| AWS IAM | Grants the EC2 instance access to the AWS resources it uses. |
| AWS Systems Manager | Provides shell access and runs deployment commands on EC2. |

## The wake engine

“Priya, can you share your first update?” and “Ayush, can you give us some updates about your login page?” both ask for an update. Only the second should wake Ayush.

**Name check.** The [matcher](api/app/engine/name_check.py) looks for names, nicknames and similar sounds on every line. A nearby question or request can bring the next AI check forward. Live checks triggered within the five-second gap wait until it expires.

**Rules and evidence.** Every 15 seconds of meeting time, the [runner](api/app/engine/runner.py) asks Bedrock to apply the plain-language rules to new speech. After six seconds of silence, it also checks any pending live lines. The [checker](api/app/engine/ai_check.py) accepts up to three decisions per check and rejects quotes that lack an exact or close match in the new lines.

**Noise control.** For calls and notifications, the [filter](api/app/engine/noise.py) suppresses repeated rules for 90 seconds and near-duplicate quotes for 120 seconds. A second call within five minutes becomes a notification. You can rate each alert. At the next meeting, the checker receives up to ten recent thumbs-down examples.

### What the replay caught

Nova Pro caught **4/4 moments with zero false alarms** in each of five runs on the [same practice transcript](fixtures/practice.transcript.json). Three runs used custom rules and two used automatic rules.

The [four moments](fixtures/practice.expected.json) were a budget cap, a request for Ayush's update, a launch date change and a payment bug assignment. The date change came 32.88 seconds after the update call. In all five runs, the cooldown turned that second call into a notification.

The [logged evaluation](docs/eval-log.md#final-comparison-on-the-practice-fixture) used 45 seconds of context. The current checker uses 120 seconds. Replay starts from text, so these results exclude live transcription errors such as misheard names.

## Run it yourself

Use Git, PowerShell 7, Python 3.12 or newer, Node.js 22 and npm. Start each terminal at the repository root. For AWS deployment, configure AWS CLI v2 credentials for Sydney (`ap-southeast-2`) and check access to the configured Bedrock models.

### Local development

On a fresh checkout, copy [the settings example](api/.env.example) to `api/.env`, keep `STORE=memory` and set a private `API_KEY`. Keep both environment files out of Git.

```powershell
Set-Location .\api
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
uvicorn app.main:create_app --factory --reload --port 8000
```

Check [API health](http://127.0.0.1:8000/health). In `web/.env.local`, set `BACKEND_URL=http://127.0.0.1:8000` and set `API_KEY` to the same value as in `api/.env`. In a second terminal, start the web app.

```powershell
Set-Location .\web
npm ci
npm run dev
```

Open [Rajai Mode](http://localhost:3000). Live meetings require Vexa. To exercise the wake engine without a bot, run the following from `api/` with the virtual environment active and AWS credentials for Bedrock.

```powershell
python -m scripts.eval_wake practice --runs 1
python -m scripts.eval_wake practice --auto --runs 1
```

Run `pytest` and `ruff check .` in `api/`. Stop the development server before running `npm run lint` and `npm run build` in `web/`.

### Deploy on AWS

For a **new** stack, run these commands from the repository root. For an existing stack, follow the [server update instructions](infra/README.md#deploy-the-server-and-https-endpoints) to preserve its parameters.

```powershell
aws cloudformation deploy --template-file infra/template.yaml --stack-name rajai-mode --capabilities CAPABILITY_NAMED_IAM --region ap-southeast-2
if ($LASTEXITCODE -ne 0) { throw "Stack creation failed" }
.\infra\deploy-server.ps1
.\api\.venv\Scripts\python.exe .\infra\outputs_to_env.py rajai-mode
```

1. Copy the printed table and bucket settings into `api/.env`. Set a nonempty `API_KEY`, the VAPID key pair and `VAPID_SUBJECT` for Web Push.
2. Follow the [EC2 runbook](deploy/ec2/RUNBOOK.md) to set up Vexa and its CPU worker, then [deploy the app](deploy/ec2/RUNBOOK.md#our-services) through Systems Manager.
3. Follow the [web hosting guide](docs/web-hosting.md) to allow `WebUrl` in S3 CORS and set `WEB_BASE_URL` for alert links. Open `WebUrl` on the phone and enable alerts. On iPhone, add the site to the Home Screen and open it from there first.
4. Set `API_URL` in `api/.env` to the stack's `ApiUrl`. From `api/`, run `python -m scripts.preflight` to check the deployed services and saved push subscription.

## Limits

- **Join now only.** Future scheduling is unavailable. The host must admit the bot. After ten minutes in the lobby, the app requests a stop and marks the join as failed.
- **Meeting support.** We tested English meetings on Microsoft Teams. Vexa also supports Zoom and Google Meet. We haven’t tested Zoom. Google Meet blocked the signed-out bot in meetings hosted by personal Gmail accounts.
- **Phone behavior.** “Call me” uses Web Push and an alarm. It places no phone call. iOS and browser restrictions limit a locked phone to the usual notification sound, subject to device settings. Keep the app open, awake and armed in Bedside mode for automatic alarm and voice playback. If the browser blocks playback, choose **Tap to hear the alert**.
- **Bot limits.** The two-vCPU, 8 GiB server runs one meeting bot at a time. The bot cannot show a photo tile or post in meeting chat.
- **Shared demo account.** There is no sign-in. Anyone with the public app URL can read meetings and control the bot. Use a demonstration meeting with everyone's consent. [Vexa diagnostics can retain audio](docs/stt-check.md#vexa-v01228-source-evidence).

## Built with

- Next.js 15, React, TypeScript and Tailwind CSS
- Python, FastAPI, Uvicorn, Pydantic, boto3 and HTTPX
- Vexa v0.12.28, faster-whisper, RapidFuzz and Jellyfish
- Web Push, VAPID, service workers and Docker Compose

## Licence

MIT, see [LICENSE](LICENSE)
