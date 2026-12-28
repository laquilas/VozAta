# Phase 58 — GPU support (CUDA) downloaded on the PC

## Goal

The installers no longer carry the NVIDIA cuBLAS / cuDNN libraries (1.8 GB of the 2.4 GB
installed, most of the ~1 GB installer). Whoever installs chooses: the setup offers **Download GPU
support** (shown, and ticked, when the PC has an NVIDIA driver); without it the engine
transcribes on the CPU. The download can also be run later (`vozata-engine cuda install`, or the
setup again).

## Depends on

13, 56, 57

## Read first

- `transcription/cuda.py`, `transcription/faster_whisper.py`
- `packaging/engine.spec`, `packaging/build.ps1`, `packaging/speakers.iss`

## Scope

- **CUDA runtime**: `%LOCALAPPDATA%\VozAta\cuda` (`Settings.cuda_runtime_dir`), with the same
  `nvidia/<lib>/bin` layout as the pip wheels. `transcription/cuda_runtime.py` downloads the
  pinned wheels (`nvidia-cublas-cu12` 12.9.2.10, `nvidia-cudnn-cu12` 9.27.0.42, ~1.2 GB) from
  PyPI, checks their SHA-256 against PyPI's, extracts only the DLLs and writes `ready.json`.
- `register_cuda_dlls` also registers the runtime folder. `WHISPER_DEVICE=auto` in the packaged
  engine without any CUDA folder goes straight to the CPU model (no GPU model download first).
- `vozata-engine cuda install | status [--json] | remove`, with download progress lines.
- **Build**: never bundles CUDA (the `CPU_ONLY` switch and `-CpuOnly` go).
- **Installers** (`packaging/gpu.iss`, included by both): the task, only on a PC with
  `nvidia-smi.exe`, ticked; runs `cuda install` in a console; uninstall removes the runtime
  unless the other product is still installed (like `speakers.iss`).

## Acceptance criteria

- [x] The installers are under ~450 MB and hold no `nvidia` folder.
- [x] `vozata-engine.exe cuda install` on the reference machine downloads and extracts the DLLs;
      the packaged engine then transcribes on the GPU.
- [x] Without the runtime the packaged engine transcribes on the CPU without downloading the GPU
      model.

## Tests

Wheel lookup (the win_amd64 file and its digest), download with progress and digest check (a bad
digest leaves nothing), extraction of only the DLLs, readiness, removal; the DLL folder
registration with the runtime; the CPU shortcut of `auto`; the CLI.

## Out of scope

A Download GPU support button in the apps (the setup and the command cover it), other CUDA
versions.

## Kickoff prompt

> Start phase 58 (`docs/roadmap/phases/58-cuda-on-demand.md`): read its *Read first* files,
> write `plans/58-cuda-on-demand.md`, then implement it task by task.

## Manual check (2026-10-23, reference machine)

- Engine suite: 2664 passed, coverage 99.41 %; ruff clean. The version goes to **0.3.1** (the
  0.2.1 installers with CUDA were already handed out).
- `build.ps1 -Version 0.3.1`: `VozAta-Setup-0.3.1.exe` **174 MB** and
  `VozAta-Worker-Setup-0.3.1.exe` **171 MB** (were 1,054 / 1,050 MB); the engine folder is 415 MB
  and holds no `nvidia` folder.
- `vozata-engine.exe cuda install` (packaged): both wheels from PyPI, SHA-256 checked, 14 DLLs,
  1,831 MB in `%LOCALAPPDATA%\VozAta\cuda`, 602 s on this connection.
- The packaged worker (scratch folder, port 8790, `WHISPER_MODEL=large-v3`, offline) transcribed
  15 s of the TTS meeting on the GPU in 13.5 s including the model load. With the CUDA folder
  moved aside it went straight to the CPU model (no GPU attempt; 19.3 s with
  `WHISPER_CPU_MODEL=large-v3`), same text.
- `install-test.ps1 -Worker` passed, including the removal of stand-in speaker and CUDA runtimes
  on uninstall (the real ones moved aside and restored).
- The installers' GPU option needs a person (`__pendent__`).

## Progress

- **Branch:** `feature/58-cuda-on-demand`
- **Status:** ready for PR
- **Updated:** 2026-10-23 18:40
- **Next step:** open the PR and merge it; copy the installers to the pen drive when it is back.

### Steps

- [x] Phase start
- [x] Engine: CUDA runtime download, DLL registration, the CPU shortcut
- [x] CLI `cuda install | status | remove`
- [x] Packaging: no CUDA in the build; `gpu.iss` in both installers (its Check function lives in `speakers.iss`: one [Code] section)
- [x] Docs (INSTALL GPU support, remote-worker, architecture)
- [x] Suites; build; GPU check with the downloaded runtime; copy to F:
- 2026-12-27, RTX 3060: setup 0.4.1 with `/TASKS=gpu` (silent) ended with 0 in 364 s with the CUDA
  libraries in place. Transcription by the client itself on that GPU was not checked.
