"""Build the speaker runtime on this PC (phase 56): `vozata-engine speakers install`.

`uv` (shipped next to the packaged engine) creates a Python 3.13 environment — it downloads its
own Python — and installs the pinned torch / pyannote. An import check then writes `ready.json`,
so a half-done install is never taken for a ready one. The versions match the development
environment of the reference machine.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

from vozata.diarization.runtime import SpeakerRuntime

PYTHON = "3.13"
# Bump whenever TORCH / PYANNOTE change (phase 68): a runtime with an older revision is offered
# the update. 1 = torch 2.11 / pyannote.audio 4.0.7 (every runtime built before the revision).
REVISION = 2
STAGED_MARKER = "ready.new.json"  # the check writes here; renamed to ready.json at the end
OLD_PREFIX = "old-"  # an environment no longer in use, renamed before it is deleted
# torch 2.14.1 for PYSEC-2025-194; on Windows / Python 3.13 it is on the cu130 index, not cu128.
# CUDA 13 needs an NVIDIA driver >= 580; with an older one DIARIZATION_DEVICE=auto uses the CPU.
# torchaudio stops at 2.11 and torchcodec 0.17 accepts torch >= 2.11.
TORCH = ("torch==2.14.1", "torchaudio==2.11.0")
PYANNOTE = ("pyannote.audio==4.2.0", "torchcodec==0.17.0")
CUDA_INDEX = "https://download.pytorch.org/whl/cu130"
CPU_INDEX = "https://download.pytorch.org/whl/cpu"
# Runs in the new environment: the marker is written only when both packages import.
CHECK = (
    "import json, sys, torch, pyannote.audio; "
    "open(sys.argv[1], 'w', encoding='utf-8').write(json.dumps({"
    "'torch': torch.__version__, 'cuda': torch.version.cuda, "
    "'pyannote': pyannote.audio.__version__}))"
)

Runner = Callable[[list[str], Mapping[str, str]], int]  # argv, environment additions -> exit code
Say = Callable[..., None]  # a step key (`cli.speakers.<key>`) and its parameters


def install(
    runtime: SpeakerRuntime,
    *,
    cuda: bool,
    run: Runner,
    say: Say,
    remove_tree: Callable[[Path], None] = lambda path: shutil.rmtree(path, ignore_errors=True),
    if_outdated: bool = False,
    rename: Callable[[Path, Path], None] = os.replace,
) -> bool:
    """Build the runtime, or keep it when it is ready, current and still imports. False when a
    step failed (it was said which). An outdated runtime (phase 68) is rebuilt in a new folder
    beside it and replaced only once the new one passes the check, so a failed update keeps
    the old one working. `if_outdated` touches nothing unless the runtime is outdated."""
    if runtime.is_ready():
        _prune(runtime.root, runtime.venv, remove_tree, rename)
    outdated = runtime.is_outdated(REVISION)
    if if_outdated and not outdated:
        say("not_needed")
        return True
    env = _uv_env(runtime)
    if (
        not outdated
        and runtime.is_ready()
        and run([str(runtime.python), "-c", "import torch, pyannote.audio"], env) == 0
    ):
        say("already_ready", folder=runtime.root)
        return True
    target = runtime.root / f"venv-{REVISION}"
    if outdated:
        say("outdated", old=runtime.revision(), new=REVISION)
    if target.exists():  # a failed attempt, or the broken environment itself
        remove_tree(target)
    if not outdated:  # missing or broken: nothing worth keeping
        runtime.marker.unlink(missing_ok=True)
    staged = runtime.root / STAGED_MARKER
    python = str(target / "Scripts" / "python.exe")
    index = CUDA_INDEX if cuda else CPU_INDEX
    uv = str(runtime.uv)
    steps: list[tuple[str, list[str]]] = [
        ("step_python", [uv, "venv", "--python", PYTHON, str(target)]),
        ("step_torch", [uv, "pip", "install", "--python", python, *TORCH, "--index-url", index]),
        # TORCH again: a dependency that asks for a newer torch would otherwise make uv replace the
        # CUDA build by PyPI's, which torchaudio cannot load (seen with torch 2.11, 2026-12-27).
        ("step_pyannote", [uv, "pip", "install", "--python", python, *TORCH, *PYANNOTE]),
        ("step_check", [python, "-c", CHECK, str(staged)]),
    ]
    say("start", folder=runtime.root, variant="CUDA" if cuda else "CPU")
    for key, argv in steps:
        say(key)
        if run(argv, env) != 0:
            staged.unlink(missing_ok=True)
            remove_tree(target)
            say("failed", step=key)
            return False
    _switch(runtime, staged, target)
    _prune(runtime.root, target, remove_tree, rename)
    remove_tree(runtime.root / "cache")
    say("done", folder=runtime.root)
    return True


def _prune(
    root: Path,
    keep: Path,
    remove_tree: Callable[[Path], None],
    rename: Callable[[Path, Path], None],
) -> None:
    """Delete every environment folder but `keep`. Each is renamed first: one a running child
    still holds cannot be, so it is left whole for the next install instead of half-deleted."""
    for folder in sorted(root.glob("venv*")):
        if folder.is_dir() and folder != keep:
            try:
                rename(folder, root / f"{OLD_PREFIX}{folder.name}")
            except OSError:
                continue
    for folder in sorted(root.glob(f"{OLD_PREFIX}*")):
        remove_tree(folder)


def _switch(runtime: SpeakerRuntime, staged: Path, target: Path) -> None:
    """Point `ready.json` at the new environment in one step (`os.replace`)."""
    try:
        details = json.loads(staged.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        details = {}
    if not isinstance(details, dict):
        details = {}
    details.update(revision=REVISION, venv=target.name)
    staged.write_text(json.dumps(details), encoding="utf-8")
    os.replace(staged, runtime.marker)


def _uv_env(runtime: SpeakerRuntime) -> dict[str, str]:
    """Everything `uv` downloads stays in the runtime folder; no user config is read."""
    return {
        "UV_PYTHON_INSTALL_DIR": str(runtime.root / "python"),
        "UV_CACHE_DIR": str(runtime.root / "cache"),
        "UV_PYTHON_PREFERENCE": "only-managed",
        "UV_NO_CONFIG": "1",
        "PYTHONNOUSERSITE": "1",
    }
