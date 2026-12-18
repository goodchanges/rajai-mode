# CPU transcription check for Rajai Mode

**Use Vexa's own CPU worker with `base.en`, int8 and two threads.** The built-in client
and server worked together on the Sydney `m7i-flex.large`. Use the
[runbook](../deploy/ec2/RUNBOOK.md#6-install-vexas-cpu-worker) to install or repeat the check.

## What ran on EC2

The main Docker network was `vexa-v012_vexa`. nginx listened on its IPv4 gateway
`172.18.0.1:8083`. The worker image measured 1,633,439,463 bytes (1.52 GiB) with
`docker image inspect`. The separate `/app/models` volume used 141 MiB.
The image is built locally, so the exact size can vary between builds.

| Check | Observed result |
| --- | --- |
| Worker and meeting API | CPU, int8, `base.en`, 2 threads. Forced meeting API health check returned 200. |
| Dummy Teams spawn with `transcribe_enabled=true` | POST returned 201. The spawned bot reached `/health` and saw `healthy`, `base.en`, `cpu`. |
| Bot's `@vexa/transcribe-whisper` client | A 2.585 s synthetic Flite clip became a real WAV upload. It returned “The login page is ready for testing.” in 1.296 s with one segment and seven words. |
| Missing credentials | A separate unauthenticated multipart WAV request returned 401. |
| Cleanup | Bot DELETE returned 200. Temporary key removal returned 204. No running meeting bot remained. EC2 was stopped and its state verified. |

During the smoke test, `free -h` reported 1.7 GiB used, 5.9 GiB available of 7.6 GiB,
and 0 B of 4 GiB swap in use. A single `docker stats --no-stream` sample showed
86.11% CPU and 336.9 MiB for the worker, 54.91% and 230.3 MiB for the bot, and
0.03% and 2.805 MiB for nginx. Docker counts 100% per CPU. The worker later sampled
at 0.14% CPU. These are snapshots during a brief synthetic test. Sustained load,
Teams admission, microphone capture, speaker names and final transcript delay still
need a real meeting. See [step 9](../deploy/ec2/RUNBOOK.md#9-verify-a-real-teams-transcript).

## Local practice recording

[benchmark_stt.py](../api/scripts/benchmark_stt.py) decoded `fixtures/practice.m4a` locally
to 16 kHz mono. Each model used `cpu_threads=2`, int8, English, VAD, word timestamps,
beam size 5 and Vexa's decoding thresholds. One warm-up and model loading were excluded.
The timer includes full consumption of the segment generator. The 151.104 s file gave
75 complete two-second windows. Four below Vexa's RMS gate and the partial tail were
excluded. The remaining 71 were timed once each without prompts. This measures inference
on the laptop, excluding HTTP and Teams, and does not simulate EC2 contention.

| Model | Mean | Median | p95 | Max | Under 3 s | 30 s input, 76–106 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `base.en` | 1.509 s | 1.442 s | 1.826 s | 3.564 s | 68/71 | 3.036 s |
| `small.en` | 4.281 s | 4.115 s | 5.348 s | 5.728 s | 0/71 | 9.560 s |
| `tiny.en` | 0.675 s | 0.654 s | 0.810 s | 1.140 s | 71/71 | 1.964 s |

The 94–96 s window produced “your login page.” in 1.705 s with `base.en` and 3.732 s
with `small.en`. `tiny.en` returned “your noggin pitch.” in 0.591 s. Longer, overlapping
windows were checked separately because the live buffer resends unconfirmed speech.

| Model | 86–96 s question, no prompt | 98–104 s response, no prompt |
| --- | --- | --- |
| `base.en` | 1.407 s · We will pick up this letter. I wish can you give us some update about your login page | 1.361 s · Login page is almost done, just the OTV screen is left. |
| `small.en` | 4.406 s · We will pick up this letter I wish can you give us some update about your login page | 4.131 s · Login page is almost done, just the OTP screen is left. |
| `tiny.en` | 1.049 s · We will pick up this letter. Are you, can you give us some update about your login page? | 1.028 s · Login page is almost done. Just the OTP screen is left |

In the two direct-address excerpts (86–96 and 134–142 s), exact “Ayush” appeared
once for `base.en`, zero times for `small.en` (“I wish”, “Aayush”) and zero times for
`tiny.en` (“Are you”, “are you sure”). A separate `Ayush, Ayu` prompt recovered “Ayush”
in the login question for all three models, but all omitted it on the payment request.
None reproduced “Ayushman” in the 37–45 s slice. These are spot checks on three short excerpts from the practice fixture. The stock Teams pipeline supplies
prior confirmed speech as context. It does not seed Rajai names automatically.
Use `base.en` for the demo and test the name aloud. `tiny.en` is faster but lost the
key phrase in the short window. `small.en` fell behind even the two-second cadence.

### Repeat locally

From PowerShell in the project root, with the ignored recording and pinned Vexa clone
present, run the following. The isolated environment uses the worker's lockfile,
including faster-whisper 1.2.1 and CTranslate2 4.8.0 on Python 3.12. The first run may
download model weights. Audio stays local.

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $PWD 'vendor\stt-py312'
uv sync --project vendor/vexa/core/meetings/services/transcription --frozen --no-install-project --python 3.12 --system-certs
.\vendor\stt-py312\Scripts\python.exe -B -u api/scripts/benchmark_stt.py base.en small.en tiny.en
```

## Vexa v0.12.28 source evidence

Paths refer to [f1a62fb](https://github.com/Vexa-ai/vexa/tree/f1a62fbbdfd2c98cb162582d82c31fe8102acc89)
under `vendor/vexa/`. The local checkout and the server's `HEAD` matched this commit.

- `deploy/compose/docker-compose.yml:201–203,359–361,420` and
  `core/runtime/src/runtime_kernel/docker_backend.py:197–199` place spawned bots on the
  main bridge. `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/service.py:467–525,761–768`
  resolves URL, token and model. User Settings take priority. Missing STT or cached
  configuration failures can return 503. `bot_spawn/invocation.py:179–183` passes these
  settings into the bot.
- In that meeting API package, `config.v1.json:677–696` and `config_preflight.py:157–187,228–240`
  define a second caller. The meeting API sends a one-second tone with a 15 s timeout
  and a 900 s cache. `bot_spawn/service.py:226–235,474,768` shows the separate diagnostic
  capture default. Disabling meeting recording alone does not guarantee no audio retention.
- `core/meetings/services/bot/src/pipeline.ts:417–427,461–465` creates the client in the
  Node bot. `core/meetings/modules/mixed-pipeline/src/teams-csrc-gmeet-pipeline.ts:187–245`
  uses per-speaker virtual channels and prior confirmed text. In `core/meetings/modules/buffer/src/gmeet-compatible-buffer.ts:185–195,661–755` the bot checks every 2 s, normally
  submits at least 2 s, skips in-flight and low-RMS windows, and resends the entire
  unconfirmed portion. Windows can grow from 2 to 4 to 6 s and beyond. The 30 s
  trim/flush threshold is not a fixed chunk length. End-of-turn flushes can be shorter.
- `core/meetings/modules/whisper/src/transcription-client.ts:105–154,168–261,301–345`
  strips trailing slashes and appends `/v1/audio/transcriptions` unless already present.
  The multipart POST uses `Authorization: Bearer <token>`. It sends `file` (`audio.wav`,
  `audio/wav`, mono 16 kHz signed little-endian PCM16), `model` (default `whisper-1`),
  `response_format=verbose_json` (can fall back to `json`), `timestamp_granularities=word`
  and optional `language` and `prompt`. The live caller leaves `max_speech_duration_s`
  and `min_silence_duration_ms` unset. Timeout is 30 s per attempt with three retries
  after 1, 2 and 4 s for network errors, timeouts, 429 and 5xx.
- The same client at lines 4–27 and 268–295 reads `language`, `language_probability`,
  `duration` and `segments[]` with `start`, `end`, `text`, `avg_logprob`, `no_speech_prob`,
  `compression_ratio` and `words` (word, start, end, probability). It rebuilds text
  after confidence filtering, using top-level `text` only if no segments were supplied.
- `deploy/transcription/docker-compose.cpu.yml:7–36`, `.env.example:5–23` in that directory
  and `nginx.conf:12–20,52–76` define a CPU-only worker and proxy. The example selects
  `large-v3-turbo` and an empty key. Explicitly override both. The CPU file fixes
  `DEVICE=cpu` and `COMPUTE_TYPE=int8`. `core/meetings/services/transcription/Dockerfile.cpu:4–33`
  builds from source. Under that service, `src/transcription/main.py:82–100,124–148,177–196,240,319–374,501–551,558–634`
  defines authentication, the two-request CPU admission limit, 120 s worker backstop,
  model load, health, decoding and response. `MODEL_SIZE` selects the actual model
  independently of the multipart model field.
