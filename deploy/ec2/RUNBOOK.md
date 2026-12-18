# Vexa on the Rajai server

Use the Sydney EC2 instance in Session Manager as `ssm-user`. Run one bot at a time on the
`m7i-flex.large` (2 vCPU, 8 GiB). This check covers joining and leaving a Google Meet you host.
It disables recording and transcription. CPU speech-to-text comes in step 2.3.

The server checks out [Vexa v0.12.28](https://github.com/Vexa-ai/vexa/tree/v0.12.28) at
`f1a62fbbdfd2c98cb162582d82c31fe8102acc89`. Setup checks that commit and pins both
`IMAGE_TAG=v0.12.28` and `BROWSER_IMAGE=vexaai/vexa-bot:v0.12.28`. The upstream `v012` tag moves.

<!-- Vexa v0.12.28 sources: releases/v0.12.28/candidate-images.json (stable_tag, images),
deploy/compose/.env.example:27-39 and deploy/compose/Makefile:65-85 (pull and bot image). -->

## 1. Run setup

First make sure the public Rajai repository contains this runbook and `setup.sh`.
Use the GitHub owner and repository name only, for example `your-handle/WinterHacks`.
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

## 5. Join and leave your test Meet

Open a Google Meet you host and tell participants the AI notetaker is joining.
Enter just the meeting code, without the URL or any query string.

```bash
read -rp 'Meet code (xxx-xxxx-xxx): ' meet_id
if [[ $meet_id =~ ^[a-z]{3}-[a-z]{4}-[a-z]{3}$ ]]; then
    body=$(jq -nc --arg code "$meet_id" '{
        meeting_url: ("https://meet.google.com/" + $code),
        bot_name: "Ayush (AI notetaker)",
        transcribe_enabled: false, recording_enabled: false
    }')
    vexa_request -X POST "$base/bots" -H 'Content-Type: application/json' \
        --data "$body" | jq '{platform, native_meeting_id, status, detail}'
else
    unset meet_id
    echo 'Check the Meet code and repeat this block.'
fi
```

A successful request returns HTTP 201. Admit **Ayush (AI notetaker)** in Meet.
Run the next command until `status` is `active`. If it says `awaiting_admission`,
check the host's admission prompt. No transcript or alerts are expected.

```bash
vexa_status
```

Stop the bot even if it is still waiting for admission.

```bash
vexa_request -X DELETE "$base/bots/google_meet/${meet_id:?Meet code missing}"
vexa_status
```

Confirm the bot leaves Meet. Repeat `vexa_status` until the meeting disappears.
A second stop can return 404 for an already stopped bot. Check status before retrying.

<!-- Vexa sources: docs/docs/api/meetings.mdx (send, running bots and stop),
core/meetings/services/meeting-api/src/meeting_api/ paths: bot_spawn/router.py:339-368,446-471,531
(URL and flags), bot_spawn/service.py:498-515 (STT gate), collector/meeting_link.py:94-96
(google_meet), lifecycle/stop_router.py:106-145 (stop and 404). -->

## 6. Troubleshoot

```bash
cd /opt/vexa/deploy/compose || exit 1
free -h
df -h /
sudo docker ps -a
sudo docker compose -p vexa-v012 -f docker-compose.yml logs --tail 80 gateway meeting-api runtime admin-api
sudo docker ps -a --filter ancestor=vexaai/vexa-bot:v0.12.28
```

For the joining bot, copy its container ID from the last command while it still exists.

```bash
read -rp 'Bot container ID: ' bot_id
sudo docker logs --tail 80 "$bot_id"
```

- For a 401, check the gateway health, then `unset VEXA_API_KEY` and repeat step 4.
- For a 503 about transcription, check that the POST sent the Boolean `transcribe_enabled: false`.
- For a bot stuck joining, check the host prompt, the runtime logs and available memory.
  A successful `storage-init` exits after checking storage. The other core services should stay up.
- If the shell disconnects, repeat step 4 and set `meet_id` to the original meeting code to stop
  the bot. Avoid sending a second POST.

When finished, run `unset VEXA_API_KEY`. To pause the server between tests, use
`.\infra\server-stop.ps1` from PowerShell on your PC. Resume with `.\infra\server-start.ps1`.

<!-- Vexa sources: deploy/compose/Makefile:10,296-301 (project, file and logs),
deploy/compose/docker-compose.yml (storage-init, runtime, gateway and meeting-api). -->
