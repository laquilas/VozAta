# Phase 68 — Update the speaker runtime when its pinned versions change

## Goal

A PC whose speaker runtime (phase 56) was built with older pins keeps them forever today:
`speakers install` sees a runtime that imports and says "already ready". Since 2026-12-05 the
pins moved to torch 2.14.1 (PYSEC-2025-194) and pyannote.audio 4.2.0, so every PC installed
before keeps the vulnerable torch 2.11. This phase makes an outdated runtime visible and
updatable, without ever losing a working one.

Raised in `__pendent__` after the dependency updates of 2026-12-05; the user asked for it on
2026-12-07.

## Depends on

56, 67

## Read first

- [phase 56](56-speakers-on-demand.md), [phase 67](67-installer-maintenance.md)
- `engine/src/vozata/diarization/runtime.py`, `runtime_install.py`, `cli/speakers.py`,
  `worker/tasks.py`, `worker/app.py`
- `ui/src/VozAta.Worker/ViewModels/WorkerAppViewModel.cs`, `packaging/speakers.iss`

## Scope

- **Runtime revision**: `runtime_install.REVISION` is an integer bumped whenever the pins change
  (2 = torch 2.14.1 / pyannote.audio 4.2.0). `ready.json` records `revision` and `venv` (the
  folder of the environment). A marker without `revision` but with the `torch` version (every
  runtime built before this phase) is revision 1; a marker with neither (the `{}` written by the
  packaging test scripts) has no known revision and is never outdated.
- **Outdated is not missing**: `SpeakerRuntime.is_outdated(current)` is true when the runtime is
  ready and its revision is lower than `current`. `is_ready()` does not change: an outdated
  runtime keeps identifying speakers until the new one is ready. Only *older* counts, so two
  products from phase 68 on, sharing `%LOCALAPPDATA%\VozAta\speakers`, never downgrade each
  other's runtime. A product from before phase 68 (0.4.0 and older) only knows `venv`: after an
  update it reports speakers as not installed until it is updated too (see the notes).
- **Safe rebuild**: `speakers install` on an outdated runtime builds the new environment in a new
  folder (`venv-<revision>`) next to the one in use, checks it, then switches `ready.json` to it
  (written atomically) and deletes the old folder. Each old folder is renamed first
  (`old-<name>`) and only then deleted: one a running child still holds cannot be renamed, so it
  stays whole and is removed by the next `speakers install` (any mode, at its start). A failed step leaves the old runtime and marker
  untouched. A fresh or broken runtime is built the same way.
- **`speakers install --if-outdated`** does nothing unless the runtime is ready and outdated
  (what the installer runs on an update).
- **Status**: `speakers status --json` adds `revision` and `outdated`; the text status says when
  an update is available.
- **Worker**: `GET /local/status` tasks get `outdated` (speakers only, else false); VozAta Worker
  shows "Oferecido · atualização disponível" and the speakers button reads **Atualizar
  identificação de participantes** (same install, then restart).
- **Installer**: when `%LOCALAPPDATA%\VozAta\speakers\ready.json` exists, a ticked task
  "Update speaker identification if a newer version is needed" runs
  `vozata-engine speakers install --if-outdated` in a console (both installers; skipped in a
  silent setup). When the other product is installed with an older version, the setup says to
  update it too.

## Design notes

- No automatic rebuild at engine start: it is a ~3 GB download that could start in the middle of
  a meeting, and cu130 needs an NVIDIA driver ≥ 580 (an older driver means the CPU).
- The desktop app on a meeting PC has no speakers download (phase 56, out of scope); there the
  installer task covers it.
- `cuda_runtime.py` (phase 58) has the same gap for the CUDA libraries; not covered here.

## Acceptance criteria

- [x] An old `ready.json` (torch version, no revision) is reported outdated; `{}` is not.
- [x] `speakers install` rebuilds an outdated runtime into a new folder and switches to it; a
      failed step keeps the old one ready.
- [x] A newer revision than the engine's is kept as it is.
- [x] `speakers install --if-outdated` is a no-op on a missing or current runtime.
- [x] VozAta Worker shows the update and its button; the installers offer the update task
      (tests and a compiled `installer.iss`; the setup run is in `__pendent__`).
- [x] Every string in en / pt-BR / es; contracts updated; engine and UI checks pass locally.

## Tests

Marker revision (old, `{}`, current, newer, unreadable), `venv` from the marker, the outdated
rebuild (new folder, marker switched, old folder removed, failure keeps the old one),
`--if-outdated`, status JSON/text, worker task `outdated`, the worker app row and button.

## Out of scope

Rebuilding at engine start; the CUDA libraries runtime (phase 58).

## Kickoff prompt

> Execute phase 68 of the roadmap (`docs/roadmap/phases/68-speakers-runtime-update.md`),
> following `docs/roadmap/README.md`.

## Progress

- **Branch:** `feature/68-speakers-runtime-update`
- **Status:** ready for PR
- **Updated:** 2026-12-07
- **Next step:** merge PR #92; the manual checks are in `__pendent__` (phase 68).

### Steps

- [x] Start the phase (README status, Progress)
- [x] Engine: runtime revision, outdated state, safe rebuild in a new folder, `--if-outdated`, status
- [x] Engine: worker task `outdated` on `/local/status`
- [x] VozAta Worker: update row and button
- [x] Installers: update task; docs (architecture, worker-api, INSTALL)
- [x] Local CI (engine 3051 passed, 98 %; UI 1090 passed, format clean), `__pendent__`
- [x] Review fixes: old folders renamed before delete and pruned at every install; the setup
      update task skipped when silent and a warning when the other product is older; both
      installers compiled; a real CPU update on a scratch root (revision 1 `venv` to `venv-2`,
      torch 2.14.1+cpu, pyannote 4.2.0, old folder gone)
- [x] PR #92

### Decisions and notes

- The installer change was checked by compiling `installer.iss` (Inno Setup 6, the 0.4.0 build
  folder) into the scratchpad; the setup run itself is in `__pendent__`.
- **Mixed versions on one PC** (VozAta and VozAta Worker share the runtime): an engine from
  before phase 68 looks only for `venv`, which the update replaces by `venv-2`. Keeping the
  environment at `venv` (swap by rename) was rejected: a venv that `uv` built elsewhere is not
  guaranteed to start after a rename, and the swap fails while a child holds it. Instead both
  products are updated together; the setup warns when the other one is older. If the old one's
  **Download** is used meanwhile, it builds `venv` with the old pins, and the next update of the
  new one moves to `venv-2` again (no loop once both are updated).
- A real CPU update ran on a scratch root with the 0.4.0 build's `uv.exe` (see Steps).
- Revision integer instead of comparing package versions: "older" is unambiguous, and torch's
  version string carries a `+cu…` / `+cpu` suffix.
- 2026-12-27, the GPU PC (RTX 3060), revision 1 to 2 from VozAta Worker 0.4.1: `status --json` said
  `"revision": 1, "outdated": true`; meetings got their speakers from the old runtime during the
  download; a network failure stopped the first try and the old runtime kept working; the second ended
  with `"revision": 2, "venv": "venv-2"` and no `venv`. The pyannote step now repeats the torch pins:
  without them uv had replaced torch while installing the 0.4.0 runtime.
