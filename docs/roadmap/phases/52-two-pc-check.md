# Phase 52 — Two-PC end-to-end check

## Goal

Check by hand, with two real PCs, the worker parts that phases 44–47 and 51 could only check on
one PC or through view-model tests: discovery and pairing across the network, a real opus-mt
translation on the worker, a diarization job on the worker cancelled when a recording takes
priority, and the Config → Worker switches and sidebar line in the running app. A script runs the
API parts so the check is repeatable after every worker change.

## Depends on

51

## Read first

- [phase 45](45-worker-speakers.md), [phase 46](46-worker-translation.md),
  [phase 47](47-worker-app.md), [phase 51](51-worker-every-task.md)
- `docs/roadmap/worker-api.md`, `docs/roadmap/api-contract.md` (`/worker/discover`,
  `/worker/pair`, `/settings/test/worker`, `/health`, `/sessions`), `docs/remote-worker.md`

## Scope

**Script `scripts/two_pc_check.py`** (developer tool, run on the client PC with the repo's
`.venv`; English console output like `build.ps1`):

| Step | What it does | Pass when |
|------|--------------|-----------|
| discover | `GET /worker/discover` on the client engine | the worker (by name or id) is listed with a LAN address, not loopback |
| pair | `POST /worker/pair {url, code}` with the code typed from the GPU PC | 200; `WORKER_URL` / `WORKER_TOKEN` saved in the client engine's scratch `.env` |
| health | `GET /health` on the worker with the token | `capabilities` has speech, translation (and speakers on the speakers edition) |
| translate | `POST /translate` a known Portuguese sentence → English | non-empty English text, not equal to the input |
| diarize + cancel | `POST /diarize` a generated WAV, then `DELETE` after it is `running` | state `cancelled` within 5 s |
| pre-emption (`--record`) | a recorded meeting (a speech WAV played on the output); while its queue diarize step runs on the worker, a second recording with live transcription | paused only when that recording uses this PC's GPU (`--local-speech` + CUDA), else kept running; the meeting then finishes with its speakers |

It talks to a **scratch client engine** it starts on a free port with its own `OUTPUT_DIR`,
`DATABASE_PATH` and `.env` (never the user's), and prints a pass / fail table. The pure parts
(step logic, result table, WAV generation) are importable and tested with `httpx.MockTransport`.

**Checklist `docs/two-pc-check.md`**: prerequisites (both PCs on one Private network, firewall
rules from the worker app, speakers edition and `HF_TOKEN` on the GPU PC), how to run the script,
and the UI steps it cannot do: Config → Worker "Find workers" and pairing in the app, the three
"use the worker for …" switches saved and reloaded, the sidebar line "Worker: host" during a
recording and "This PC (worker off)" after the worker app is closed, the fallback notification.

**Results**: each run is recorded in *Decisions and notes* below (what passed, what was found
and fixed).

## Design notes

- Only the reference machine is available to the session that builds this phase: it runs the
  script against a worker on this PC on other ports, bound to `0.0.0.0` so it has an id and
  answers discovery (`--code auto` reads its code from `/local/status`). The real two-PC run is
  the user's, following the checklist; its result goes into this file afterwards.
- The script needs no GPU on the client PC: by default the client engine uses
  `STT_PROVIDER=vozata_worker` (`--local-speech` switches speech to this PC).

## Acceptance criteria

- [x] `scripts/two_pc_check.py` runs every API step against a worker and prints a pass / fail
      table; its pure parts have unit tests.
- [x] `docs/two-pc-check.md` lists the manual UI steps with the expected result of each.
- [x] One run recorded here (on one PC at least; two PCs when available).

## Tests

Step logic with `httpx.MockTransport` (pass, fail, timeout), WAV generation, table rendering,
scratch environment never pointing at the real `.env` / database.

## Out of scope

Automating the UI steps (UI Automation across two PCs), CI for the script.

## Kickoff prompt

> Start phase 52 (`docs/roadmap/phases/52-two-pc-check.md`) once phase 51 is merged: read its
> *Read first* files, write `plans/52-two-pc-check.md`, then implement it task by task.

## Progress

- **Branch:** `feature/52-two-pc-check`
- **Status:** ready for PR
- **Updated:** 2026-10-23
- **Next step:** open the PR to `main`. Phase 52 is the last planned phase; the next ones come from
  the backlog (README) when the user picks them. Still to do by the user: the real two-PC run with
  `docs/two-pc-check.md`, recorded here.

### Steps

- [x] Implementation plan (`plans/52-two-pc-check.md`)
- [x] Script core: scratch `.env`, synthetic WAV, results table, discover / pair / health
- [x] Script: translate, diarize + cancel, pre-emption
- [x] Script runtime: scratch engine process, playback, command line
- [x] Checklist `docs/two-pc-check.md`
- [x] Full suites, one recorded run, phase done

### Decisions and notes

- Commits stay local until the PR (user rule, 2026-10-20).
- A diarize step that runs on the worker is pre-empted by a recording only when the client PC has
  CUDA (`gpu_gate.speakers_fallback`: its fallback would run pyannote on this GPU); the script
  expects `paused` with CUDA and `running` without it.
- The step logic has 93 % coverage (`pytest tests/scripts --cov=two_pc_check`); `scripts/` sits
  outside the engine package, so the engine coverage gate does not count it.
- Correction of the note above, found by the first real run: a recording pre-empts the worker
  diarize step only when it loads a model on this PC's GPU (`LiveGpuLease`: local live Whisper, its
  worker fallback, or the local live embedder). With speech on the worker the recording uses no GPU
  here and the step keeps running. The script's second recording transcribes live, and a pause is
  expected only with `--local-speech` and CUDA on the client. The scratch engine is now stopped when
  its start times out, and `/health` gets 15 s (it probes Ollama).
- Run of 2026-10-23, one PC (the reference machine as both sides): a scratch worker (`.venv`,
  `0.0.0.0:8780`, discovery UDP 8781, `HF_TOKEN` in its process environment, its own folder) and
  `two_pc_check.py --code auto --record --play <30.6 s two-voice TTS WAV>`. Default mode: discover,
  pair, health (speech, speakers, translation), translate ("Let's postpone the beta release until
  next Tuesday."), diarize + cancel (cancelled 0.0 s after DELETE) all passed; pre-emption showed
  the step was not paused, which led to the correction above. With `--local-speech`: every step
  passed, pre-emption "diarize step paused by the recording on this GPU, then finished: 3
  speaker(s)". Found and fixed: the scratch engine was left running when its start timed out, and
  `/health` needs more than 2 s. Engine 2468 tests (99.5 %), UI 912 + 25, ruff (src, tests, scripts)
  and dotnet format clean. The scratch worker, client folders and processes were removed. Not
  checked: two PCs, the manual UI steps of the checklist (they need the user at both PCs).
- Run of 2026-12-27, two PCs: client on the reference machine (RTX 3050), VozAta Worker 0.4.1
  on the GPU PC (RTX 3060), over Wi-Fi, `two_pc_check.py --code <code> --record --play <speech WAV>`:

  | Step | Result |
  |---|---|
  | discover, pair, health | PASS (speech, speakers, translation) |
  | translate | PASS ("Let's postpone the beta release until next Tuesday.") |
  | diarize + cancel | PASS |
  | pre-emption | PASS: kept running on the worker; with `--local-speech` paused, then finished |

  Repeated on speaker runtime revision 2: the same, except one "diarize + cancel" that failed with
  "Server disconnected" and passed when repeated (the worker process had not restarted). In the app,
  with app and worker on the GPU PC: Find workers, pairing, Test and the three switches saved and
  reloaded. Not checked: the sidebar while recording, worker off, the fallback notification.
