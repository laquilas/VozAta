# VozAta — Roadmap

Near-real-time meeting transcription (microphone + system audio) with LLM-generated meeting
minutes. A Python **engine** (capture, speech-to-text, minutes) exposes a local HTTP + WebSocket
API consumed by an Avalonia (C#) **desktop UI**. User-facing text is localized in English (default),
Brazilian Portuguese and Spanish.

This roadmap is designed so that **each phase can be executed by a fresh session with a cleared
context**. Read only what the phase asks for.

## How to run a session

1. Read this README (you are here).
2. **Resume before starting anything new.** A session can end at any time (tokens run out, the PC
   shuts down), so the work in progress lives on its feature branch, not in `main`. Run
   `git fetch`, then look for unmerged phase branches (`git branch -a --list "*feature/*"`,
   `gh pr list`). If one exists: check it out, run `git status` for uncommitted work, read the
   phase file's **Progress** section and continue from its *Next step*. Skip steps 3–6.
3. Pick the **first phase with status `todo` whose dependencies are all `done`** (or the phase the
   user names). Phases in the same parallel group can run in separate sessions at the same time.
4. Read **only** that phase file and the documents listed in its *Read first* section.
5. Until phase 00 is `done`, [standards.md](standards.md) replaces the project `CLAUDE.md` files.
6. Create the branch `feature/<NN-slug>` (e.g. `feature/03-transcription`). Its **first commit**
   sets the phase status to in progress (`feature/NN-slug`) in the table below and appends the
   **Progress** section ([template](#progress-section-template)) to the phase file, listing the
   planned steps.
7. Implement with TDD; respect [standards.md](standards.md). One logical change per commit, and
   **every commit also updates Progress** (tick the step, set *Next step*, record decisions and
   blockers) and is pushed — the branch on GitHub always shows exactly where work stopped.
8. Tick every acceptance criterion in the phase file, then set the phase status to `done` in the
   table below and the Progress status to `ready for PR`.
9. If the phase changes a shared contract (config key, endpoint, event, data-model field), update
   [architecture.md](architecture.md) or [api-contract.md](api-contract.md) in the same branch.

## Shared documents

| Document | Contents |
|----------|----------|
| [architecture.md](architecture.md) | Components, ports, SOLID mapping, data flow, stitching algorithm, data model, config keys, i18n, speaker identification, VRAM ordering, environment facts |
| [api-contract.md](api-contract.md) | Engine HTTP endpoints and WebSocket events, each tagged with the phase that implements it |
| [standards.md](standards.md) | Coding standards; the exact content of the three `CLAUDE.md` files created in phase 00 |
| [optimizations.md](optimizations.md) | Review of `streaming-translator` and the design behind phases 25–29 and the context prompt in 19 |
| [waves.md](waves.md) | Parallel waves for the remaining phases, rules for parallel sessions, and a start/resume prompt per phase |

## Status

Status values: **todo** (not started) · **in progress** (`feature/NN-slug`) (work lives on that
branch and is **not** in `main` yet: never delete the branch) · **done** (merged into `main`).

| # | Phase | Depends on | Status |
|---|-------|------------|--------|
| 00 | [Foundation](phases/00-foundation.md) | — | done |
| 01 | [Engine core](phases/01-engine-core.md) | 00 | done |
| 02 | [Audio capture and files](phases/02-audio.md) | 01 | done |
| 03 | [Transcription](phases/03-transcription.md) | 01 | done |
| 04 | [Minutes generation](phases/04-minutes.md) | 01 | done |
| 05 | [Session and CLI (MVP)](phases/05-session-cli.md) | 02, 03, 04 | done |
| 06 | [Engine API](phases/06-engine-api.md) | 05 | done |
| 07 | [UI skeleton](phases/07-ui-skeleton.md) | 06 | done |
| 08 | [UI devices and level meters](phases/08-ui-devices-levels.md) | 07 | done |
| 09 | [UI session history](phases/09-ui-history.md) | 07 | done |
| 10 | [UI settings](phases/10-ui-settings.md) | 07 | done |
| 11 | [Export, tray and pause](phases/11-export-tray-pause.md) | 08, 09 | done |
| 12 | [External STT API](phases/12-external-stt.md) | 05 | done |
| 13 | [Packaging](phases/13-packaging.md) | 11 | done |
| 14 | [Speaker identification (post-session)](phases/14-diarization-post.md) | 05 | done |
| 15 | [Speaker identification (live)](phases/15-diarization-live.md) | 14, 06 | done |
| 16 | [UI speaker rename](phases/16-ui-speaker-rename.md) | 09, 14 | done |
| 17 | [Crash recovery](phases/17-crash-recovery.md) | 06 | done |
| 18 | [Echo dedupe](phases/18-echo-dedupe.md) | 05, 27 | done |
| 19 | [Custom vocabulary](phases/19-custom-vocabulary.md) | 06, 10 | done |
| 20 | [Minutes templates](phases/20-minutes-templates.md) | 04, 07 | done |
| 21 | [Editable transcript](phases/21-editable-transcript.md) | 09 | done |
| 22 | [Cross-session search](phases/22-search.md) | 09 | done |
| 23 | [Action items export](phases/23-action-items.md) | 04, 09 | done |
| 24 | [Ask the meeting](phases/24-ask-the-meeting.md) | 09, 22 | done |
| 25 | [LLM VRAM release](phases/25-llm-vram-release.md) | 04 | done |
| 26 | [Capture first, load later](phases/26-capture-first.md) | 06, 07 | done |
| 27 | [Pause-based segmentation (VAD)](phases/27-vad-segmentation.md) | 05 | done |
| 28 | [Live interim text](phases/28-live-partials.md) | 27, 07 | done |
| 29 | [Live translation (optional)](phases/29-live-translation.md) | 06, 07 | done |
| 30 | [Storage port](phases/30-storage-port.md) | 17, 23 | done |
| 31 | [SQLite session database](phases/31-sqlite-database.md) | 30 | done |
| 32 | [Audio in SQLite](phases/32-audio-in-sqlite.md) | 31 | done |
| 33 | [Folder to database migration](phases/33-folder-migration.md) | 31, 32 | done |
| 34 | [UI design system](phases/34-ui-design-system.md) | 13 | done |
| 35 | [Toggl-style shell and timer bar](phases/35-toggl-shell.md) | 34 | done |
| 36 | [Meetings list grouped by day](phases/36-meetings-by-day.md) | 35, 31 | done |
| 37 | [Session detail page and audio player](phases/37-detail-and-player.md) | 36, 32 | done |
| 38 | [Config page redesign](phases/38-config-page.md) | 35 | done |
| 39 | [Audio delete, export and import](phases/39-audio-export-delete.md) | 32, 37 | done |
| 40 | [Background processing queue](phases/40-background-processing.md) | 17, 26, 37 | done |
| 41 | [Live transcription toggle](phases/41-record-only.md) | 40 | done |
| 42 | [Model download progress bar](phases/42-download-progress.md) | 26, 35 | done |
| 43 | [Ollama on another PC](phases/43-remote-ollama.md) | 40 | done |
| 44 | [Worker: server and remote speech](phases/44-worker-speech.md) | 43 | done |
| 45 | [Worker: speaker identification](phases/45-worker-speakers.md) | 44 | done |
| 46 | [Worker: translation and one-switch setup](phases/46-worker-translation.md) | 44, 45 | done |
| 47 | [Worker app and automatic discovery](phases/47-worker-app.md) | 44 | done |
| 48 | [Minutes so far and the partial-minutes list](phases/48-minutes-so-far.md) | 40, 41 | done |
| 49 | [Minutes of a time range](phases/49-minutes-of-a-range.md) | 48 | done |
| 50 | [Voice commands](phases/50-voice-commands.md) | 48 | done |
| 51 | [The installed worker ships every task](phases/51-worker-every-task.md) | 45, 46, 47 | done |
| 52 | [Two-PC end-to-end check](phases/52-two-pc-check.md) | 51 | done |
| 53 | [More language model providers](phases/53-llm-providers.md) | 43, 38 | done |
| 54 | [Suggest recording when a meeting app is in a call](phases/54-meeting-detection.md) | 11, 35 | done |
| 55 | [WER benchmark](phases/55-wer-benchmark.md) | 27, 40 | done |
| 56 | [Speaker identification downloaded on the PC](phases/56-speakers-on-demand.md) | 14, 45, 51 | done |
| 57 | [A separate installer for VozAta Worker; version 0.2.1](phases/57-worker-installer.md) | 47, 56 | done |
| 58 | [GPU support (CUDA) downloaded on the PC](phases/58-cuda-on-demand.md) | 13, 56, 57 | done |
| 59 | [Voice command status in the menu; request history per meeting](phases/59-voice-status-and-history.md) | 48, 49, 50 | done |
| 60 | [Import an audio file as a meeting](phases/60-audio-import.md) | 39, 40, 41 | done |
| 61 | [Recorder process: record first, never lose audio](phases/61-recorder-process.md) | 40, 41, 60 | done |
| 62 | [Engine gate, retry connection, reattach after a crash](phases/62-engine-gate.md) | 61 | done |
| 63 | [Options editable during the recording](phases/63-live-options.md) | 61 | done |
| 64 | [Minutes skipped at Stop and the marker](phases/64-minutes-skipped.md) | 61 | done |
| 65 | [Record every audio device, choose the sources automatically](phases/65-all-sources.md) | 61, 63 | done |
| 66 | [Sources kept per meeting; change the selection after the meeting](phases/66-sources-after-meeting.md) | 65 | done |
| 67 | [Installer maintenance: Update, Reinstall, Remove](phases/67-installer-maintenance.md) | 13, 57, 58 | done |
| 68 | [Update the speaker runtime when its pins change](phases/68-speakers-runtime-update.md) | 56, 67 | done |

**Order chosen by the user (2026-10-22)**: finish 44, then 47, 48, 49, 50, then 45 and 46.

**Parallel groups** (independent once their dependencies are done): 02 / 03 / 04 · 08 / 09 / 10 ·
12 / 14 / 17 / 18 · 20 / 21 / 22 · 25 / 26 / 27 · 28 / 29 · 30 / 34 · 31 / 35 ·
32 / 36 / 38 · 33 / 37 · 40 / 42 · 41 / 43 · 45 / 47 / 48 · 49 / 50 · 62 / 63 / 64 · 65 / 67.

**Milestones**
- **M1 — CLI MVP** (00–05): record, live transcript in the terminal, three WAVs, minutes.
- **M2 — Desktop app** (06–11): Avalonia UI with start/stop, devices, history, settings, export.
- **M3 — Distribution** (12–13): external STT option and installer.
- **M4 — Intelligence** (14–24): speakers, recovery, echo dedupe, vocabulary, templates, editing,
  search, action items, Q&A.
- **M5 — Live quality** (25–29, from [optimizations.md](optimizations.md)): GPU release after
  minutes, instant start, pause-based segmentation, live interim text, live translation.
- **M6 — Storage and UI refresh** (30–39): sessions, transcripts and audio in one SQLite database
  (`vozata.db`) with automatic migration of old folders; a Toggl Track–style desktop UI (sidebar,
  timer bar, meetings by day, in-app player) and a redesigned Config page (`.env` stays the source).
- **M7 — Back-to-back meetings** (40–43): Stop frees the recorder and meetings are processed in a
  background queue with progress; optional audio-only recording; model download progress;
  minutes on an Ollama server elsewhere on the local network.
- **M8 — Work on another PC** (44–47): a VozAta worker on a GPU PC of the local network runs
  speech, speakers and translation; this PC falls back to local work when the worker is off; the
  worker has its own app and is found and paired from the Config page.
- **M9 — In-meeting minutes and commands** (48–50): minutes of what was said so far without
  stopping the recording, minutes of a time range of a recorded meeting, and voice commands
  ("VozAta, gere a ata").
- **M10 — Worker in the field** (51–52): the installed worker offers every task (translation in
  every build, speakers downloaded on the PC since 56) and says why one is missing; a two-PC check
  (script + checklist) for discovery, pairing, translation, cancel and the app's worker switches.
- **M11 — Choice and tuning** (53–55): minutes on an OpenAI-compatible server or Anthropic,
  a suggestion to record when Teams / Zoom is in a call, and a WER benchmark to tune the
  transcription defaults.
- **M12 — Resilient recording** (61–64): a small recorder process records from the first second
  and never loses audio, even when the engine or the app crashes; only the parts that need the
  engine wait for it, with a retry; options editable during the recording; minutes skipped and
  marked when the engine is not ready.
- **M13 — Every device, safe updates** (65–67): every microphone and output recorded at once,
  the sources with speech chosen automatically (changeable during and after the meeting); an
  installer that updates, reinstalls or removes, keeping the data unless asked; an outdated
  speaker runtime updated beside the one in use (68).

## Dependency graph

```mermaid
graph LR
  P00[00 Foundation] --> P01[01 Engine core]
  P01 --> P02[02 Audio]
  P01 --> P03[03 Transcription]
  P01 --> P04[04 Minutes]
  P02 --> P05[05 Session + CLI]
  P03 --> P05
  P04 --> P05
  P05 --> P06[06 Engine API]
  P05 --> P12[12 External STT]
  P05 --> P14[14 Diarization post]
  P05 --> P18[18 Echo dedupe]
  P27 --> P18
  P06 --> P07[07 UI skeleton]
  P06 --> P15[15 Diarization live]
  P06 --> P17[17 Crash recovery]
  P06 --> P19[19 Vocabulary]
  P14 --> P15
  P07 --> P08[08 Devices + levels]
  P07 --> P09[09 History]
  P07 --> P10[10 Settings]
  P07 --> P20[20 Templates]
  P04 --> P20
  P10 --> P19
  P08 --> P11[11 Export/tray/pause]
  P09 --> P11
  P11 --> P13[13 Packaging]
  P09 --> P16[16 Speaker rename]
  P14 --> P16
  P09 --> P21[21 Editable transcript]
  P09 --> P22[22 Search]
  P09 --> P23[23 Action items]
  P04 --> P23
  P22 --> P24[24 Ask the meeting]
  P09 --> P24
  P04 --> P25[25 LLM VRAM release]
  P06 --> P26[26 Capture first]
  P07 --> P26
  P05 --> P27[27 VAD segmentation]
  P27 --> P28[28 Live partials]
  P07 --> P28
  P06 --> P29[29 Live translation]
  P07 --> P29
  P17 --> P30[30 Storage port]
  P23 --> P30
  P30 --> P31[31 SQLite database]
  P31 --> P32[32 Audio in SQLite]
  P31 --> P33[33 Folder migration]
  P32 --> P33
  P13 --> P34[34 UI design system]
  P34 --> P35[35 Toggl shell]
  P35 --> P36[36 Meetings by day]
  P31 --> P36
  P36 --> P37[37 Detail + player]
  P32 --> P37
  P35 --> P38[38 Config page]
  P32 --> P39[39 Audio export/import]
  P37 --> P39
  P17 --> P40[40 Background queue]
  P26 --> P40
  P37 --> P40
  P40 --> P41[41 Live transcription toggle]
  P26 --> P42[42 Download progress]
  P35 --> P42
  P40 --> P43[43 Remote Ollama]
  P43 --> P44[44 Worker: speech]
  P44 --> P45[45 Worker: speakers]
  P44 --> P46[46 Worker: translation]
  P45 --> P46
  P44 --> P47[47 Worker app + discovery]
  P40 --> P48[48 Minutes so far]
  P41 --> P48
  P48 --> P49[49 Minutes of a range]
  P48 --> P50[50 Voice commands]
  P45 --> P51[51 Worker ships every task]
  P46 --> P51
  P47 --> P51
  P51 --> P52[52 Two-PC check]
  P43 --> P53[53 LLM providers]
  P38 --> P53
  P11 --> P54[54 Meeting detection]
  P35 --> P54
  P27 --> P55[55 WER benchmark]
  P40 --> P55
  P14 --> P56[56 Speakers on demand]
  P45 --> P56
  P51 --> P56
  P47 --> P57[57 Worker installer]
  P56 --> P57
  P57 --> P58[58 CUDA on demand]
  P48 --> P59[59 Voice status + history]
  P49 --> P59
  P50 --> P59
  P39 --> P60[60 Audio file import]
  P40 --> P60
  P41 --> P60
  P40 --> P61[61 Recorder process]
  P41 --> P61
  P60 --> P61
  P61 --> P62[62 Engine gate]
  P61 --> P63[63 Live options]
  P61 --> P64[64 Minutes skipped]
  P61 --> P65[65 Every audio device]
  P63 --> P65
  P65 --> P66[66 Sources after the meeting]
  P13 --> P67[67 Installer maintenance]
  P57 --> P67
  P58 --> P67
  P56 --> P68[68 Speaker runtime update]
  P67 --> P68
```

## Backlog (not scheduled)

Empty: phases 53–55 took the last items.

## Phase file template

Every file in `phases/` has the same sections: **Goal · Depends on · Read first · Scope ·
Design notes · Acceptance criteria · Tests · Out of scope · Kickoff prompt**. The kickoff prompt is
the message to paste into a fresh session to start the phase. While the phase is being worked on,
it also has a **Progress** section at the end.

## Progress section template

Appended to the phase file by the first commit of the phase branch and updated by every commit
after it. It is the hand-off note for the next session, so *Next step* must be specific enough to
continue without any other context.

```markdown
## Progress

- **Branch:** `feature/NN-slug`
- **Status:** in progress | blocked | ready for PR
- **Updated:** YYYY-MM-DD HH:MM
- **Next step:** <the exact next action, e.g. "make test_stitch_overlap pass in stitching.py">

### Steps

- [x] <step> — `<short sha>`
- [ ] <step>

### Decisions and notes

- <deviations from the plan, assumptions, blockers, anything the next session must know>
```
