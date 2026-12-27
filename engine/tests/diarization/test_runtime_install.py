from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from vozata.diarization.runtime import SpeakerRuntime
from vozata.diarization.runtime_install import CPU_INDEX, CUDA_INDEX, REVISION, install


class _Run:
    """Records each command; `fail` names the step (argv[1] or `-c`) that exits 1. The check
    step writes the marker, as the real one does."""

    def __init__(self, fail: str | None = None) -> None:
        self.fail = fail
        self.calls: list[tuple[list[str], Mapping[str, str]]] = []

    def __call__(self, argv: list[str], env: Mapping[str, str]) -> int:
        self.calls.append((argv, env))
        label = " ".join(argv[1:3])
        if self.fail and self.fail in label:
            return 1
        if argv[1] == "-c" and len(argv) == 4:
            Path(argv[3]).write_text("{}", encoding="utf-8")
        if argv[1] == "venv":
            python = Path(argv[-1]) / "Scripts" / "python.exe"
            python.parent.mkdir(parents=True)
            python.write_bytes(b"")
        return 0


def _runtime(tmp_path: Path) -> SpeakerRuntime:
    return SpeakerRuntime(tmp_path / "speakers", tmp_path / "bundle")


def test_a_fresh_install_runs_every_step_and_marks_the_runtime_ready(tmp_path: Path) -> None:
    runtime, run, said = _runtime(tmp_path), _Run(), []
    removed: list[Path] = []

    ok = install(
        runtime,
        cuda=True,
        run=run,
        say=lambda key, **p: said.append(key),
        remove_tree=removed.append,
    )

    assert ok and runtime.is_ready()
    uv, python = str(runtime.uv), str(runtime.python)
    assert [argv for argv, _ in run.calls] == [
        [uv, "venv", "--python", "3.13", str(runtime.venv)],
        [
            uv,
            "pip",
            "install",
            "--python",
            python,
            "torch==2.14.1",
            "torchaudio==2.11.0",
            "--index-url",
            CUDA_INDEX,
        ],
        # the torch pins again: without them uv may replace the CUDA torch by a newer PyPI one
        [
            uv,
            "pip",
            "install",
            "--python",
            python,
            "torch==2.14.1",
            "torchaudio==2.11.0",
            "pyannote.audio==4.2.0",
            "torchcodec==0.17.0",
        ],
        [python, "-c", run.calls[3][0][2], str(runtime.root / "ready.new.json")],
    ]
    assert said == ["start", "step_python", "step_torch", "step_pyannote", "step_check", "done"]
    assert removed == [runtime.root / "cache"]
    env = run.calls[0][1]
    assert env["UV_PYTHON_INSTALL_DIR"] == str(runtime.root / "python")
    assert env["UV_CACHE_DIR"] == str(runtime.root / "cache")


def test_without_an_nvidia_gpu_the_cpu_torch_is_installed(tmp_path: Path) -> None:
    run = _Run()

    install(_runtime(tmp_path), cuda=False, run=run, say=lambda key, **p: None)

    assert run.calls[1][0][-2:] == ["--index-url", CPU_INDEX]


def test_a_failed_step_stops_and_leaves_no_marker(tmp_path: Path) -> None:
    runtime, run, said = _runtime(tmp_path), _Run(fail="pip install"), []

    ok = install(runtime, cuda=True, run=run, say=lambda key, **p: said.append((key, p)))

    assert not ok and not runtime.is_ready()
    assert len(run.calls) == 2
    assert said[-1] == ("failed", {"step": "step_torch"})


def test_a_failed_check_leaves_no_marker(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)

    ok = install(runtime, cuda=True, run=_Run(fail="-c import json"), say=lambda key, **p: None)

    assert not ok and not runtime.marker.exists()


def test_a_ready_runtime_that_still_imports_is_kept(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    install(runtime, cuda=True, run=_Run(), say=lambda key, **p: None)
    run, said = _Run(), []

    ok = install(runtime, cuda=True, run=run, say=lambda key, **p: said.append(key))

    assert ok
    assert [argv[1] for argv, _ in run.calls] == ["-c"]
    assert said == ["already_ready"]


def test_a_broken_runtime_is_built_again(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    install(runtime, cuda=True, run=_Run(), say=lambda key, **p: None)
    removed: list[Path] = []
    run = _Run(fail="-c import torch")

    def remove(path: Path) -> None:
        removed.append(path)
        if path == runtime.venv:
            (path / "Scripts" / "python.exe").unlink()
            (path / "Scripts").rmdir()
            path.rmdir()

    ok = install(runtime, cuda=True, run=run, say=lambda key, **p: None, remove_tree=remove)

    assert ok and runtime.is_ready()
    assert removed[0] == runtime.venv
    assert run.calls[1][0][1] == "venv"


def test_the_cuda_index_carries_the_pinned_torch() -> None:
    # torch 2.13+ (PYSEC-2025-194) is not on the cu128 index for Windows / Python 3.13 (2026-12-05).
    assert CUDA_INDEX == "https://download.pytorch.org/whl/cu130"


def _old_runtime(tmp_path: Path) -> SpeakerRuntime:
    """A runtime built before phase 68: `venv`, a marker without a revision."""
    runtime = _runtime(tmp_path)
    python = runtime.root / "venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    runtime.marker.write_text('{"torch": "2.11.0+cu128"}', encoding="utf-8")
    return runtime


def test_the_marker_records_the_revision_and_the_environment_folder(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)

    install(runtime, cuda=True, run=_Run(), say=lambda key, **p: None)

    marker = json.loads(runtime.marker.read_text(encoding="utf-8"))
    assert marker == {"revision": REVISION, "venv": f"venv-{REVISION}"}
    assert runtime.venv == runtime.root / f"venv-{REVISION}"
    assert not (runtime.root / "ready.new.json").exists()


def test_an_outdated_runtime_is_rebuilt_beside_the_old_one(tmp_path: Path) -> None:
    runtime, run, said, removed = _old_runtime(tmp_path), _Run(), [], []
    old = runtime.venv

    ok = install(
        runtime,
        cuda=True,
        run=run,
        say=lambda key, **p: said.append((key, p)),
        remove_tree=removed.append,
    )

    assert ok and runtime.is_ready() and not runtime.is_outdated(REVISION)
    assert runtime.venv == runtime.root / f"venv-{REVISION}" != old
    assert run.calls[0][0][1] == "venv" and run.calls[0][0][-1] == str(runtime.venv)
    assert said[0] == ("outdated", {"old": 1, "new": REVISION})
    assert sorted(removed) == sorted([runtime.root / "old-venv", runtime.root / "cache"])
    assert not old.exists()  # renamed, then deleted


def test_a_failed_update_keeps_the_old_runtime_ready(tmp_path: Path) -> None:
    runtime, removed = _old_runtime(tmp_path), []
    old = runtime.venv

    ok = install(
        runtime,
        cuda=True,
        run=_Run(fail="pip install"),
        say=lambda key, **p: None,
        remove_tree=removed.append,
    )

    assert not ok
    assert runtime.is_ready() and runtime.venv == old and runtime.is_outdated(REVISION)
    assert removed == [runtime.root / f"venv-{REVISION}"]
    assert not (runtime.root / "ready.new.json").exists()


def test_a_newer_runtime_is_kept(tmp_path: Path) -> None:
    runtime = _old_runtime(tmp_path)
    runtime.marker.write_text(json.dumps({"revision": REVISION + 1}), encoding="utf-8")
    run, said = _Run(), []

    ok = install(runtime, cuda=True, run=run, say=lambda key, **p: said.append(key))

    assert ok and said == ["already_ready"]
    assert [argv[1] for argv, _ in run.calls] == ["-c"]


def test_if_outdated_leaves_a_missing_runtime_alone(tmp_path: Path) -> None:
    runtime, run, said = _runtime(tmp_path), _Run(), []

    ok = install(
        runtime, cuda=True, run=run, say=lambda key, **p: said.append(key), if_outdated=True
    )

    assert ok and run.calls == [] and said == ["not_needed"]
    assert not runtime.is_ready()


def test_if_outdated_leaves_a_current_runtime_alone(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    install(runtime, cuda=True, run=_Run(), say=lambda key, **p: None)
    run, said = _Run(), []

    ok = install(
        runtime, cuda=True, run=run, say=lambda key, **p: said.append(key), if_outdated=True
    )

    assert ok and run.calls == [] and said == ["not_needed"]


def test_if_outdated_updates_an_outdated_runtime(tmp_path: Path) -> None:
    runtime = _old_runtime(tmp_path)

    ok = install(runtime, cuda=False, run=_Run(), say=lambda key, **p: None, if_outdated=True)

    assert ok and not runtime.is_outdated(REVISION)


def test_a_leftover_folder_of_a_failed_attempt_is_cleared_first(tmp_path: Path) -> None:
    runtime, removed = _runtime(tmp_path), []
    (runtime.root / f"venv-{REVISION}").mkdir(parents=True)

    def remove(path: Path) -> None:
        removed.append(path)
        if path.name.startswith("venv"):
            path.rmdir()

    ok = install(runtime, cuda=True, run=_Run(), say=lambda key, **p: None, remove_tree=remove)

    assert ok and removed[0] == runtime.root / f"venv-{REVISION}"


def test_a_folder_still_held_by_a_child_is_left_whole_for_the_next_install(
    tmp_path: Path,
) -> None:
    runtime, removed = _old_runtime(tmp_path), []
    old = runtime.venv

    def held(source: Path, destination: Path) -> None:
        raise PermissionError(source)

    ok = install(
        runtime,
        cuda=True,
        run=_Run(),
        say=lambda key, **p: None,
        remove_tree=removed.append,
        rename=held,
    )

    assert ok and old.is_dir() and runtime.venv != old
    assert removed == [runtime.root / "cache"]


def test_the_next_install_removes_an_old_folder_left_behind(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    install(runtime, cuda=True, run=_Run(), say=lambda key, **p: None)
    (runtime.root / "venv" / "Scripts").mkdir(parents=True)  # held at the last update
    (runtime.root / "old-venv-1").mkdir()  # renamed, but its delete failed
    removed: list[Path] = []

    ok = install(
        runtime,
        cuda=True,
        run=_Run(),
        say=lambda key, **p: None,
        remove_tree=removed.append,
        if_outdated=True,
    )

    assert ok
    assert removed == [runtime.root / "old-venv", runtime.root / "old-venv-1"]
    assert runtime.venv.is_dir()
