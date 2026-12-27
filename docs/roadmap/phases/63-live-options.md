# Phase 63 — Options editable during the recording

## Goal

The conversation language, translate-to, minutes template, meeting terms, live transcription
and "generate minutes" can be changed while recording or paused. Each change applies live in
the engine and is stored in `session.json`. Devices stay fixed for the whole recording.

Requested by the user on 2026-11-03.

## Depends on

61

## Read first

- `engine/CLAUDE.md`, `ui/CLAUDE.md`, [phase 35](35-toggl-shell.md) (title `PATCH`),
  [phase 41](41-record-only.md), [phase 29](29-live-translation.md)
- `api/routes/sessions.py`, `schemas.UpdateSession`, `SessionManager.rename`, `session.py`,
  `session_pipeline.py`, `session_live.py`, `transcription/language_lock.py`,
  `transcription/stitcher.py`, `transcription/offline.py`, `RecorderPageViewModel.cs`

## Scope

**Engine**

| File | Content |
|------|---------|
| `api/schemas.py`, `routes/sessions.py` | `PATCH /sessions/{id}`: `title`, `language`, `translate_to`, `template`, `vocabulary`, `live_transcription`, `generate_minutes`, each optional; a meeting that is not live takes only title, template and the minutes flag (`409 session_not_live`) |
| `api/session_manager.py` | `update(id, SessionChanges)` replaces `rename`; options mirrored to the recorder |
| `session.py` | `RecordingSession.apply(changes)` |
| `session_meta.py` | setters; `translate_to` stored; `live_transcription_spans` |
| `transcription/language_lock.py`, `stitcher.py` | `LanguageLock.set` (`auto` detects again); hints settable |
| `session_pipeline.py`, `session_live.py`, `output/sinks.py` | live transcription on / off at runtime; sinks added and removed (translation) |
| `transcription/offline.py`, `resume.py` | at Stop, only the audio not transcribed live (the uncovered spans) |
| Observer, `api` | `session_updated` event |

**UI**

| File | Content |
|------|---------|
| `VozAta.Client` | `UpdateSessionAsync(id, SessionUpdate)`, `SessionUpdatedEvent` |
| `Services/Debouncer.cs` | the title debounce, generalized |
| `RecorderPageViewModel.cs`, `RecorderPage.axaml` | the chips enabled while recording or paused (devices only when idle); each change sent debounced (to the recorder until the engine attaches); a failed change reverts the chip |
| Resources | strings in en / pt-BR / es |

## Design notes

- Turning live transcription on mid-recording transcribes from then on; the earlier audio is
  transcribed after Stop, so the transcript has no hole and no duplicate.
- Translation needs live transcription (`409 live_transcription_off`).
- Template and minutes flag are read by the processing job; nothing else changes.

## Acceptance criteria

- [x] A language change applies to the next transcribed chunk and to `session.json`.
- [x] A term added mid-recording is a hint from the next chunk on.
- [x] Translation turned on / off mid-recording starts / stops translating.
- [x] Live transcription turned on mid-recording shows live lines; the earlier audio is
      transcribed at once from the recorder's files (better than after Stop), in order; no
      duplicates. Turned off, the rest is transcribed after Stop.
- [x] Template and minutes flag changes are used by the Stop job. *(template: read from
      `session.json` at job time; the minutes flag is phase 64's)*
- [x] en / pt-BR / es parity; coverage ≥ 80 %.

## Tests

`tests/test_session.py`, `tests/api/test_session_options.py`,
`tests/transcription/test_offline.py`, `RecorderPageViewModelTests.cs`, client tests.

## Out of scope

Changing devices during a recording.

## Kickoff prompt

> Execute phase 63 of the roadmap (`docs/roadmap/phases/63-live-options.md`), following
> `docs/roadmap/README.md`.

## Progress

- **Branch:** `feature/63-live-options` (stacked on `feature/62-engine-gate`, PR #80)
- **Status:** merged (PR #81)
- **Updated:** 2026-11-03 19:02
- **Next step:** none; the manual checks left are in `__pendent__/README.md`.

### Steps

- [x] Start the phase (README status, Progress)
- [x] Engine: `PATCH /sessions/{id}` options, `SessionManager.update`, `RecordingSession.apply`
      (language, terms, template, title, minutes flag), `session_updated`, options mirrored to
      the recording
- [x] Engine: translation on / off / changed during the recording
- [x] Engine: live transcription off and on during the recording
- [x] UI: chips editable while recording, debounced `PATCH`, `session_updated`
- [x] Docs, full suites
- [x] PR #81

### Decisions and notes

- `PATCH` with only `title` keeps the phase 35 path (`rename`); an empty body is `422`.
- `auto` set during the recording clears `session.json.language` (`language_source: auto`) until
  the language is detected again.
- Live transcription turned **on** during a recording follows the recording's files from the
  transcript's resume point (a second `TailingFileSource` per channel feeding only the chunkers):
  the earlier audio is transcribed live in order, so the transcript has no hole and no
  duplicate. This needs the recorder (phase 61); an engine-only recording answers
  `409 live_transcription_needs_recorder`. Turned **off**, the live part drains (queued windows
  are transcribed) and the rest is transcribed after Stop from the resume point.
- `live_transcription_off` already names a phase 48 error: translation without live
  transcription is `409 translation_needs_live_transcription`; no provider is
  `409 translation_unavailable`.
- Live speakers (phase 15) and voice commands (phase 50) are decided at Start: turning live
  transcription on later does not add them.
- In the app the devices chips stay locked while recording (`CanEditDevices`); live
  transcription changed while recording is not remembered as the next default.
