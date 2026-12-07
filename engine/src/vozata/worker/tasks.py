"""What the worker offers, and why a task is missing (phase 51): the worker app shows it."""

from __future__ import annotations

from dataclasses import dataclass

MISSING_EXTRA = "missing_extra"  # speaker runtime not downloaded / the extra not installed
MISSING_HF_TOKEN = "missing_hf_token"  # speakers: the pyannote models need a Hugging Face token


@dataclass(frozen=True)
class WorkerTask:
    name: str  # speech | speakers | translation
    available: bool
    reason: str | None = None  # None when available, or when the worker does not know why
    outdated: bool = False  # speakers: the runtime works but an update is available (phase 68)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "available": self.available,
            "reason": self.reason,
            "outdated": self.outdated,
        }


def worker_tasks(
    hf_token: str | None,
    *,
    translation_extra: bool,
    diarization_extra: bool,
    speakers_outdated: bool = False,
) -> list[WorkerTask]:
    """Speech always; speakers need the `diarization` extra, then `HF_TOKEN`; translation needs
    the `translation` extra. `speakers_outdated`: the speaker runtime has an update (phase 68)."""
    speakers = MISSING_EXTRA if not diarization_extra else _token_reason(hf_token)
    return [
        WorkerTask("speech", True),
        WorkerTask("speakers", speakers is None, speakers, outdated=speakers_outdated),
        _task("translation", None if translation_extra else MISSING_EXTRA),
    ]


def offered(tasks: list[WorkerTask]) -> list[str]:
    return [task.name for task in tasks if task.available]


def _task(name: str, reason: str | None) -> WorkerTask:
    return WorkerTask(name, reason is None, reason)


def _token_reason(hf_token: str | None) -> str | None:
    return None if hf_token else MISSING_HF_TOKEN
