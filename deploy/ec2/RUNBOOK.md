# Vexa on the Rajai server

Use the Sydney EC2 instance in Session Manager as `ssm-user`. Run one bot at a time on the
`m7i-flex.large` (2 vCPU, 8 GiB). Use a Teams personal meeting you host. Steps 1–5 cover first setup and a join check.
Steps 6–8 install and test CPU speech recognition. For an already configured instance,
start it with `.\infra\server-start.ps1`, wait for SSM and the containers, then go to step 9.
For standalone tests, run `.\infra\server-stop.ps1` from your PC when finished, including on failure. Leave the server running for Amplify checks.

The server checks out [Vexa v0.12.28](https://github.com/Vexa-ai/vexa/tree/v0.12.28) at
`f1a62fbbdfd2c98cb162582d82c31fe8102acc89`. Setup checks that commit and pins both
`IMAGE_TAG=v0.12.28` and `BROWSER_IMAGE=vexaai/vexa-bot:v0.12.28`. The upstream `v012` tag moves.

<!-- Vexa v0.12.28 sources: releases/v0.12.28/candidate-images.json (stable_tag, images),
deploy/compose/.env.example:27-39 and deploy/compose/Makefile:65-85 (pull and bot image). -->

## 1. Run setup

First make sure the public Rajai repository contains this runbook and `setup.sh`.
Use the GitHub owner and repository name only, for example `goodchanges/rajai-mode`.
Start Bash in Session Manager and keep the same shell through step 5. Stop if a command fails.

```bash
bash
```

```bash
set -o pipefail
sudo cloud-init status --wait
if [[ ! -d /opt/rajai/.git ]]; then
    read -rp 'GitHub owner/repository: ' repo
    sudo git clone "https://github.com/$repo.git" /opt/rajai
fi
sudo bash /opt/rajai/deploy/ec2/setup.sh
cat /opt/rajai/deploy/ec2/VEXA_VERSION
sudo swapon --show
```

Look for `Ready`, the tag and commit above, and a `4G` entry for `/swapfile`. Setup reuses the
CloudFormation swap file or creates it before Docker starts. An undersized or invalid file
stops setup for inspection. Rerunning setup fast-forwards Rajai and preserves existing secrets.

Setup installs Docker Engine 26+ and Compose from [Docker's Ubuntu repository](https://docs.docker.com/engine/install/ubuntu/).
It adds `ubuntu` and `ssm-user` to the Docker group. These accounts can control the host.
Use `sudo` in the current session. The new group membership applies on the next login.

## 2. Check credentials before first start

The private configuration lives at `/opt/vexa/deploy/compose/.env`. Setup replaces the
published defaults **before** PostgreSQL initializes. Each of these settings gets a separate
`openssl rand -hex 32` value.

- `ADMIN_TOKEN` (the example has `dev-admin-token`), `INTERNAL_API_SECRET`,
  `VEXA_DISPATCH_SIGNING_KEY` and `NEXTAUTH_SECRET`
- `DB_PASSWORD`, `MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY`
- `VEXA_FLOWS_API_KEY` and `VEXA_FLOWS_TIMELINE_KEY`

```bash
cd /opt/vexa/deploy/compose || exit 1
sudo stat -c '%a %U %n' .env
sudo grep -E '^(IMAGE_TAG|BROWSER_IMAGE|DOCKER_GID|RECORDING_ENABLED)=' .env
sudo docker compose -p vexa-v012 -f docker-compose.yml config --services
```

Expect `600 root .env`, the two pinned image settings, the Docker socket group ID and
`RECORDING_ENABLED=false`. Only the main Compose services should appear. The root Makefile
leaves `deploy/transcription` separate. Leave `TRANSCRIPTION_SERVICE_URL` and
`TRANSCRIPTION_SERVICE_TOKEN` empty for this test. No GPU service needs disabling.

If setup flags an existing default, use `sudoedit /opt/vexa/deploy/compose/.env` and
replace just that value with a fresh `openssl rand -hex 32` result in a private session.
Preserve initialized database and storage credentials unless rotating them in the services too.
Rerun setup, then repeat step 3 to apply changes. Keep the file, key output and logs private.

<!-- Vexa sources: deploy/compose/.env.example:42-77,97-116,268-276 (credentials and separate STT),
deploy/compose/mint-dev-env.sh (only mints three blank values), deploy/compose/docker-compose.yml
(postgres, storage, runtime group_add, meeting-api defaults and loopback bindings). -->

## 3. Start Vexa

Run `make all` at the Vexa repository root. It pulls the release images, starts Compose,
and prints local URLs and a new API key. This Bash command keeps the key in `VEXA_API_KEY`
and shows the remaining progress. Keep shell tracing off.

```bash
cd /opt/vexa || exit 1
set +x
VEXA_API_KEY=$(sudo make all | awk '
    /API key[[:space:]]*:[[:space:]]*vxa_/ { print $NF; next }
    { print > "/dev/stderr" }
')
base=http://127.0.0.1:18056
curl -fsS --retry 10 --retry-connrefused --retry-delay 3 "$base/health"
```

Look for `Vexa is up`, a gateway on port `18056` and a successful health response.
Warnings about missing transcription and agent model credentials are expected.
Port `18057` is the local admin API. Keep both ports on loopback.

<!-- Vexa sources: Makefile:18-19, deploy/compose/Makefile:71-85,271-295,
deploy/compose/README.md (health), deploy/compose/docker-compose.yml:120,432. -->

## 4. Check the API key

The normal path reuses the key from step 3. The fallback runs `provision-token` from
`deploy/compose` and reads `ADMIN_TOKEN` from its root-only `.env`. Each mint creates another
valid key. If you reconnect to Session Manager, start Bash and run this block again.

```bash
set +x
set -o pipefail
cd /opt/vexa/deploy/compose || exit 1
base=http://127.0.0.1:18056
if [[ ${VEXA_API_KEY:-} != vxa_* ]]; then
    VEXA_API_KEY=$(sudo bash -c 'ADMIN_TOKEN="$(sed -n "s/^ADMIN_TOKEN=//p" .env)" make -s provision-token')
fi
vexa_request() {
    curl -sS --fail-with-body -H @- "$@" <<<"X-API-Key: ${VEXA_API_KEY:?Key missing}"
}
vexa_status() {
    vexa_request "$base/bots/status" | jq '{count, running: [.running[] | {platform, native_meeting_id, status}]}'
}
vexa_status
```

Expect `count` to be zero. If a bot is already running, inspect it before proceeding.
The key lives in this shell. Use `VEXA_API_KEY` in the backend's private `api/.env` when
deploying the API in 2.6. Never put the admin token there.

<!-- Vexa sources: deploy/compose/Makefile:19-24, deploy/compose/bin/provision-token
(default admin API and bot,tx scopes), README.md:408-418, docs/docs/api/meetings.mdx:187,
core/meetings/services/meeting-api/src/meeting_api/collector/app.py:318-345. -->

## 5. Optional Teams join check without transcription

Run step 4 first. Tell everyone about the test and use a new personal Teams link.
Vexa's diagnostic signal capture can retain audio independently of the meeting recording flag.
Use only a meeting where everyone has agreed to that. See [the source notes](../../docs/stt-check.md).

Define this function in the same Bash session. It accepts a Teams personal link, hides it
during input and stops if there is already a bot. The `p` query stays in the URL.

```bash
join_teams() {
    local link body
    [[ "$1" == true || "$1" == false ]] || return 1
    vexa_request "$base/bots/status" | jq -e '.count == 0' >/dev/null || return 1
    read -rsp 'Teams link: ' link </dev/tty || return 1
    printf '\n'
    [[ $link =~ ^https://teams\.live\.com/meet/([0-9]{10,15})\?p=.+$ ]] || return 1
    meet_id=${BASH_REMATCH[1]}
    body=$(jq -nc --argjson stt "$1" --rawfile url /dev/stdin '{
        meeting_url: ($url | rtrimstr("\n")), teams_base_host: "teams.live.com",
        bot_name: "Ayush - AI notetaker", language: "en",
        transcribe_enabled: $stt, recording_enabled: false
    }' <<<"$link") || return 1
    curl -fsS -H @<(printf 'X-API-Key: %s\n' "$VEXA_API_KEY") \
        -H 'Content-Type: application/json' --data-binary @- "$base/bots" <<<"$body" |
        jq '{platform, native_meeting_id, status}'
}
stop_teams() {
    vexa_request -X DELETE "$base/bots/teams/${meet_id:?Meeting ID missing}"
    vexa_status
}
```

For the join-only test run `join_teams false`. Admit **Ayush - AI notetaker** in Teams.
Run `vexa_status` until it shows `active`, then `stop_teams`. Wait for `count` to return to
zero. If the shell disconnects, repeat step 4, set `meet_id` to the digits after `/meet/`,
define the functions again and run `stop_teams`. A second stop can return 404.

## 6. Install Vexa's CPU worker

Start with the running stack from step 3 and no active bot. The following blocks run
in Bash on EC2. For the noninteractive checks in steps 6–8, submit each complete
`sudo bash` block through SSM Run Command (`AWS-RunShellScript`, Sydney). Wait for success before continuing. The configuration
persists across stops. Do not run the GPU Compose file.

Find the Docker bridge the runtime uses for the bot. Its IPv4 gateway must be reachable
from both `meeting-api` and the bot. On our instance it was `172.18.0.1`.
Publish nginx on that address only. Leave the EC2 security group unchanged.
The script creates a private worker config once, reuses the token and rejects a different
gateway or model. The Git checkout stays pinned. The image tag is local.

```bash
sudo bash <<'RAJAI'
set -euo pipefail
set +x
{
cd /opt/vexa/deploy/compose
test "$(git rev-parse HEAD)" = f1a62fbbdfd2c98cb162582d82c31fe8102acc89
git diff --quiet HEAD -- ../transcription ../../core/meetings/services/transcription
test -z "$(docker ps -q --filter ancestor=vexaai/vexa-bot:v0.12.28)"
net=$(docker compose -p vexa-v012 -f docker-compose.yml exec -T runtime printenv DOCKER_NETWORK </dev/null)
docker network inspect "$net" | jq '.[0].IPAM.Config'
gateway=$(docker network inspect "$net" | jq -er '.[0].IPAM.Config | map(.Gateway | select(. and contains(":") == false)) | first')
cd /opt/vexa/deploy/transcription
umask 077
if [[ ! -e .env ]]; then
    tmp=$(mktemp .env.XXXXXXXX)
    trap 'rm -f -- "$tmp"' EXIT
    {
        echo "TRANSCRIPTION_LB_PORT=$gateway:8083"
        echo 'IMAGE_TAG=rajai-v0.12.28'
        echo 'MODEL_SIZE=base.en'
        echo 'COMPUTE_TYPE=int8'
        echo 'CPU_THREADS=2'
        printf 'API_TOKEN='
        openssl rand -hex 32
    } > "$tmp"
    mv "$tmp" .env
fi
test -f .env && test ! -L .env || exit 1
chmod 600 .env
for key in API_TOKEN TRANSCRIPTION_LB_PORT IMAGE_TAG MODEL_SIZE CPU_THREADS; do
    [[ $(grep -Ec "^[[:space:]]*(export[[:space:]]+)?${key}[[:space:]]*=" .env) == 1 ]] ||
        { echo "Expected one $key setting"; exit 1; }
done
grep -Eq '^API_TOKEN=[0-9a-f]{64}$' .env
for opt in "TRANSCRIPTION_LB_PORT=$gateway:8083" IMAGE_TAG=rajai-v0.12.28 MODEL_SIZE=base.en CPU_THREADS=2; do
    grep -Fxq "$opt" .env || { echo "Check $opt in the worker .env"; exit 1; }
done
stt() { docker compose -f docker-compose.cpu.yml "$@"; }
stt config --quiet
stt build transcription-worker-1
stt up -d --no-build
docker image inspect vexaai/v012-transcription-cpu:rajai-v0.12.28 --format 'CPU image bytes {{.Size}}'
stt exec -T transcription-worker-1 printenv DEVICE COMPUTE_TYPE MODEL_SIZE CPU_THREADS </dev/null
for _ in {1..100}; do
    if curl -fs --max-time 4 "http://$gateway:8083/health" | jq -e '.status == "healthy" and .model == "base.en" and .device == "cpu"' >/dev/null; then
        curl -fsS "http://$gateway:8083/health" | jq '{status,model,device,gpu_available}'
        stt exec -T transcription-worker-1 du -sh /app/models </dev/null
        exit 0
    fi
    sleep 3
done
echo 'Worker did not become healthy.'
exit 1
} </dev/null
RAJAI
```

Expect `cpu`, `int8`, `base.en`, `2` and a healthy JSON response. The first boot downloads
the model into a named volume. CPU health omits the compute type, so the worker settings
are checked separately. If the worker isn't healthy, stop here.

## 7. Connect Vexa and restart the stack

Copy the same secret from the worker file into `/opt/vexa/deploy/compose/.env` without
printing it. This changes only `TRANSCRIPTION_SERVICE_URL` and `TRANSCRIPTION_SERVICE_TOKEN`.
The URL ends at port 8083. An existing different provider needs review. Leave
`TRANSCRIPTION_MODEL` empty. Compose recreates services whose configuration changed.
The forced health check refreshes the meeting API's cached audio probe.

```bash
sudo bash <<'RAJAI'
set -euo pipefail
set +x
{
cd /opt/vexa/deploy/compose
vexa() { docker compose -p vexa-v012 -f docker-compose.yml "$@"; }
test -z "$(docker ps -q --filter ancestor=vexaai/vexa-bot:v0.12.28)"
net=$(vexa exec -T runtime printenv DOCKER_NETWORK </dev/null)
gateway=$(docker network inspect "$net" | jq -er '.[0].IPAM.Config | map(.Gateway | select(. and contains(":") == false)) | first')
url="http://$gateway:8083"
curl -fsS "$url/health" | jq -e '.status == "healthy" and .model == "base.en" and .device == "cpu"'
umask 077
python3 - "$url" <<'PY'
from pathlib import Path
import re, sys, tempfile, os
worker = Path("../transcription/.env").read_text()
tokens = re.findall(r"^API_TOKEN=([0-9a-f]{64})$", worker, re.M)
if len(tokens) != 1 or len(re.findall(r"^\s*(?:export\s+)?API_TOKEN\s*=", worker, re.M)) != 1:
    sys.exit("Expected one worker token")
path = Path(".env")
data = path.read_text()
for name, value in (("TRANSCRIPTION_SERVICE_URL", sys.argv[1]),
                    ("TRANSCRIPTION_SERVICE_TOKEN", tokens[0])):
    pattern = "^" + name + "=(.*)$"
    existing = re.findall(pattern, data, re.M)
    count = len(re.findall(r"^\s*(?:export\s+)?" + name + r"\s*=", data, re.M))
    if count != 1 or len(existing) != 1 or existing[0] not in ("", value):
        sys.exit("Review existing " + name + " before changing providers")
    data = re.sub(pattern, name + "=" + value, data, flags=re.M)
with tempfile.NamedTemporaryFile(mode="w", dir=".", delete=False) as tmp:
    tmp.write(data)
os.replace(tmp.name, path)
PY
vexa config --quiet
vexa up -d --no-build --pull never --wait --wait-timeout 180
curl -fsS --max-time 25 'http://127.0.0.1:18080/health?force=1' -o /dev/null -w 'meeting-api HTTP %{http_code}\n'
api=$(vexa ps -q meeting-api)
docker exec "$api" python -c 'import json,sys,urllib.request; h=json.load(urllib.request.urlopen(sys.argv[1]+"/health", timeout=10)); print(h["status"],h["device"],h["model"])' "$url"
stat -c '%a %U %n' .env ../transcription/.env
} </dev/null
RAJAI
```

Expect HTTP 200, `healthy cpu base.en` from inside the meeting API, and two mode-600 files.
If Vexa Settings specifies a separate transcription provider, it takes precedence.

## 8. Verify the real bot container

Use this test once after setup. It uses the default self-host account created by
`make all`, a temporary five-minute key and a dummy Teams room. No real meeting link
or practice recording is needed. The spawned bot's own client encodes synthesized
16 kHz speech as WAV and sends it using the bot's injected URL and token. The exit
handler requests deletion of the dummy bot and revokes its test key.

<details>
<summary>Run the end-to-end check on EC2</summary>

```bash
sudo bash <<'RAJAI'
set -euo pipefail
set +x
{
cd /opt/vexa/deploy/compose
admin() {
    sed -n 's/^ADMIN_TOKEN=/X-Admin-API-Key: /p' .env |
        curl -fsS --max-time 15 -H @- "$@"
}
api() {
    printf 'X-API-Key: %s\n' "$key" | curl -sS --max-time 30 -H @- "$@"
}
base=http://127.0.0.1:18056
adminbase=http://127.0.0.1:18057/admin
image=vexaai/vexa-bot:v0.12.28
room=0000000000000
url=$(sed -n 's/^TRANSCRIPTION_SERVICE_URL=//p' .env)
test -z "$(docker ps -q --filter ancestor="$image")"
user_id=$(admin "$adminbase/users/email/self-host@vexa.ai" | jq -er '.id')
testkey=$(admin -X POST "$adminbase/users/$user_id/tokens?scopes=bot,tx&expires_in=300&name=rajai-smoke")
tid=$(jq -er '.id' <<<"$testkey")
key=$(jq -er '.token' <<<"$testkey")
created=0
cleanup() {
    set +e
    if [[ $created == 1 ]]; then
        api -X DELETE -o /dev/null -w 'DELETE /bots HTTP %{http_code}\n' "$base/bots/teams/$room"
    fi
    admin -X DELETE "$adminbase/tokens/$tid" -o /dev/null -w 'Smoke key removal HTTP %{http_code}\n'
}
trap cleanup EXIT
api "$base/bots/status" | jq -e '.count == 0' >/dev/null
code=$(api -o /dev/null -w '%{http_code}' -X POST "$base/bots" -H 'Content-Type: application/json' \
    --data '{"meeting_url":"https://teams.live.com/meet/0000000000000?p=invalid","teams_base_host":"teams.live.com","language":"en","bot_name":"Ayush - AI notetaker","transcribe_enabled":true,"recording_enabled":false}') || {
    # An ambiguous network timeout may follow a successful spawn in this reserved dummy room.
    created=1
    exit 1
}
echo "POST /bots HTTP $code"
test "$code" = 201
created=1
for _ in {1..40}; do
    bot=$(docker ps -q --filter ancestor="$image")
    if [[ -n "$bot" ]]; then break; fi
    sleep 0.25
done
[[ "$bot" =~ ^[0-9a-f]{12}$ ]]
docker exec "$bot" curl -fsS --max-time 10 "$url/health" |
    jq -e '{status,model,device,gpu_available} | select(.status == "healthy" and .model == "base.en" and .device == "cpu")'
free -h
docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' &
stats=$!
ffmpeg -nostdin -v error -f lavfi -i 'flite=text=The login page is ready for testing:voice=slt' \
    -ac 1 -ar 16000 -f s16le - |
    docker exec -i -w /app/core/meetings/services/bot "$bot" node --input-type=module -e '
import { readFileSync } from "node:fs";
import { TranscriptionClient } from "@vexa/transcribe-whisper";
const cfg = JSON.parse(process.env.VEXA_BOT_CONFIG);
if (cfg.transcribeEnabled !== true || !cfg.transcriptionServiceToken ||
    cfg.transcriptionServiceUrl !== process.argv[1]) throw Error("Check the bot STT configuration");
const client = new TranscriptionClient({serviceUrl: cfg.transcriptionServiceUrl,
    apiToken: cfg.transcriptionServiceToken, model: cfg.transcriptionModel ?? undefined});
const raw = readFileSync(0);
const pcm = Float32Array.from(new Int16Array(raw.buffer, raw.byteOffset, raw.length/2), v => v/32768);
const t = Date.now();
const out = await client.transcribe(pcm, "en");
if (!out.text.trim() || !out.segments.length) throw Error("Empty STT result");
console.log(JSON.stringify({seconds:pcm.length/16000, ms:Date.now()-t, text:out.text,
    segments:out.segments.length, words:out.segments[0].words?.length}));
' "$url" 2>/dev/null | jq -e 'select(.segments > 0 and (.text | length > 0))'
wait "$stats"
} </dev/null
RAJAI
```

</details>

Expect a 201 from `POST /bots`, healthy CPU status, nonempty text about the login page,
a 200 from DELETE and a 204 for key removal. This checks inference independently of
Teams admission. Allow a few seconds for the bot to leave. If the POST or DELETE times out, check step 4.
If this test's dummy bot remains, run
`vexa_request -X DELETE "$base/bots/teams/0000000000000"` and verify again.
Check that no bot is left, the worker rejects missing credentials and the port binding
is limited to the bridge.

```bash
sudo bash <<'RAJAI'
set -euo pipefail
set +x
{
cd /opt/vexa/deploy/compose
url=$(sed -n 's/^TRANSCRIPTION_SERVICE_URL=//p' .env)
test -z "$(docker ps -q --filter ancestor=vexaai/vexa-bot:v0.12.28)"
echo 'No running meeting bot'
code=$(ffmpeg -nostdin -v error -f lavfi -i 'sine=frequency=440:duration=1' -ar 16000 -ac 1 -f wav - |
    curl -sS --max-time 10 -o /dev/null -w '%{http_code}' -F 'file=@-;filename=audio.wav;type=audio/wav' -F model=whisper-1 "$url/v1/audio/transcriptions")
echo "Unauthenticated transcription HTTP $code"
[[ $code == 401 || $code == 403 ]]
cd ../transcription
docker compose -f docker-compose.cpu.yml port transcription-api 80
docker compose -f docker-compose.cpu.yml ps --format '{{.Service}} {{.Status}}'
free -h
docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' | grep -E 'transcription|meeting-api'
} </dev/null
RAJAI
```

## 9. Verify a real Teams transcript

Use an interactive Session Manager Bash shell for the private link. Keep it out of
SSM command history. After startup, repeat step 4 and define the two step 5 functions. Check that the worker
is healthy, then join **once** with transcription enabled.

```bash
cd /opt/vexa/deploy/transcription || exit 1
sudo docker compose -f docker-compose.cpu.yml ps
join_teams true
vexa_status
```

Admit **Ayush - AI notetaker**. Once active, say “Ayush, can you give us an update on the
login page?” Pause, then ask a second speaker to reply. Poll the following command every
two seconds in a private terminal. Look for fresh, completed segments, plausible speaker
labels and the name. Check how long finalization takes. Never share the raw response.

```bash
vexa_request "$base/transcripts/teams/${meet_id:?Meeting ID missing}" |
    jq '[.segments[]? | select(.completed == true) | {speaker, text, start, end}] | .[-3:]'
```

Run `stop_teams` even if admission fails. Repeat `vexa_status` until empty.
This checks Vexa transcription. See [Our services](#our-services) for Rajai alerts. Scheduling stays disabled.

## Our services

The Rajai API runs on the host network at port 8000 and calls Vexa on
`127.0.0.1:18056`. Vexa keeps its own CPU worker from steps 6–8. Local fixture tools
use `api/requirements-stt.txt` (also included by `requirements-dev.txt`). The API image
omits faster-whisper and PyAV. The read-only fixtures mount is `/app/fixtures`.

**First deploy or config refresh.** Push the revision to `main` first. From PowerShell
in the repo root, use the API virtual environment and your Sydney AWS credentials.
The check validates a nonempty API key and the table and bucket names without printing them.

```powershell
.\api\.venv\Scripts\python.exe -B infra/deploy_api.py --check
if ($LASTEXITCODE -ne 0) { throw "Check the local API settings." }
.\infra\server-start.ps1
.\api\.venv\Scripts\python.exe -B infra/deploy_api.py
```

The helper waits for SSM, pulls `/opt/rajai`, checks the commit and builds the image.
It prepares single-line settings in memory from the PC's ignored `api/.env`, excluding
AWS credentials, profiles and local Vexa keys. It sets `STORE=dynamo`,
`RUN_SCHEDULER_POLLER=false`, `VEXA_API_URL=http://127.0.0.1:18056`,
`FIXTURES_DIR=/app/fixtures` and `WEB_BASE_URL=http://localhost:3000`.

The PC signs a five-minute S3 PUT. On EC2, `install-api-env.sh` uses the instance role
in the new image to sign a five-minute GET and pipes it to curl. Both signed URLs stay out
of SSM commands. The script mints a fresh scoped Vexa key as in step 4, verifies it, then
installs `/opt/rajai/api/.env` as root with mode 600. The PC deletes the temporary object
and checks that it is gone. Compose reads literal values with `format: raw` (v2.30+).
Keep this file and expanded Compose output private.

**Code-only updates.** The helper runs the following command automatically. For later
pushed code without config changes, run just this command through SSM as root.

```bash
bash /opt/rajai/deploy/ec2/update.sh
```

It fast-forwards Git, rebuilds with Compose, waits for the API to become healthy and
checks loopback. Verify CloudFront from the PC. Expect `ok=True` and HTTP 200.

```powershell
Invoke-RestMethod https://d8ng0e1f9ivws.cloudfront.net/health
Push-Location api
.\.venv\Scripts\python.exe -c 'import httpx; from app.config import get_settings; print(httpx.get("https://d8ng0e1f9ivws.cloudfront.net/meetings", headers={"X-API-Key":get_settings().API_KEY}, timeout=30).status_code)'
Pop-Location
```

### Amplify origin and alert links

After [Amplify Hosting](../../docs/amplify-setup.md) is live, replace the example URL
in both commands with the `main` branch origin. From the repository root on the PC,
update the stack's S3 CORS origins for selfie uploads. The script keeps localhost
and preserves the other stack parameters.

```powershell
.\infra\update-web-origin.ps1 'https://main.<id>.amplifyapp.com'
```

Through Systems Manager Run Command (`AWS-RunShellScript`), run the following as
root on the Rajai server. Push notifications use `WEB_BASE_URL` in
`/opt/rajai/api/.env` to build alert links. Repeat this step after any full
`infra/deploy_api.py` config install, which resets the value to localhost.
Keep the file private and check that no meeting is running before restarting the API.

```bash
set +x
set -eu
cd /opt/rajai
origin='https://main.<id>.amplifyapp.com'
printf '%s\n' "$origin" | grep -Eq '^https://main\.[a-z0-9-]+\.amplifyapp\.com$'
test -f api/.env
test ! -L api/.env
test "$(stat -c '%a:%u' api/.env)" = '600:0'
test "$(grep -c '^WEB_BASE_URL=' api/.env)" -eq 1
sed -i "s|^WEB_BASE_URL=.*$|WEB_BASE_URL=$origin|" api/.env
grep -Fqx "WEB_BASE_URL=$origin" api/.env
bash /opt/rajai/deploy/ec2/update.sh >/dev/null 2>&1
docker compose -f deploy/ec2/docker-compose.yml exec -T api python -c \
    'from app.config import get_settings; import sys; assert get_settings().WEB_BASE_URL == sys.argv[1]' "$origin"
```

From the PC, check that CloudFront returns HTTP 200 with `ok=True`. Leave the
server running while checking the deployed site, uploads and push links.

```powershell
Invoke-RestMethod https://d8ng0e1f9ivws.cloudfront.net/health
```

**Teams check.** With consent from everyone, use a new Teams link and the hidden prompt.
Admit **Ayush - AI notetaker** and speak the practice triggers. Ctrl+C requests a stop.

```powershell
Push-Location api
.\.venv\Scripts\python.exe -m scripts.live_smoke --api-url https://d8ng0e1f9ivws.cloudfront.net
Pop-Location
```

The API key comes from the local `api/.env`. Keep the terminal private. After testing,
run `.\infra\server-stop.ps1` from the repo root.

## 10. Troubleshoot

```bash
free -h
df -h /
sudo docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}'
sudo docker ps -a --filter ancestor=vexaai/vexa-bot:v0.12.28
cd /opt/vexa/deploy/compose || exit 1
sudo docker compose -p vexa-v012 -f docker-compose.yml ps
```

- For a gateway 401, check health, then `unset VEXA_API_KEY` and repeat step 4.
- For a transcription 503, check the worker in step 6, verify the gateway address
  and repeat step 7. Keep the worker and main token equal. A successful health GET
  alone does not test authentication.
- If a bot stays in `awaiting_admission`, check the host prompt. For logs, count only
  error categories. Raw container logs can include meeting content or secrets.

```bash
read -rp 'Bot container ID: ' bot_id
sudo docker logs --tail 80 "$bot_id" 2>&1 |
    grep -Eo 'HTTP (401|403|429|5[0-9]{2})|ECONNREFUSED|ETIMEDOUT|awaiting_admission' |
    sort | uniq -c
sudo docker compose -p vexa-v012 -f docker-compose.yml logs --tail 80 gateway meeting-api runtime admin-api 2>&1 |
    grep -Eo 'HTTP (401|403|429|5[0-9]{2})|ECONNREFUSED|ETIMEDOUT|awaiting_admission' |
    sort | uniq -c
```

When finished, run `unset VEXA_API_KEY`. From PowerShell on the PC, run
`.\infra\server-stop.ps1` and wait for the stopped confirmation.
