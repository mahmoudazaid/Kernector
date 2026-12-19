"""Offline runner controls with an injected command runner."""

from __future__ import annotations

import subprocess
from pathlib import Path

from infrastructure.contract_change.profile import APPROVED_DIGEST, IMAGE_REF
from infrastructure.contract_change.runner import OfflineOasdiffRunner, build_docker_argv


def test_docker_argv_is_offline_and_digest_pinned(tmp_path: Path) -> None:
    argv = build_docker_argv(stage_dir=tmp_path, name="case")
    assert "--network=none" in argv
    assert "--pull=never" in argv
    assert "--open" not in argv
    assert IMAGE_REF in argv
    assert APPROVED_DIGEST in IMAGE_REF
    assert "changelog" in argv
    assert "--allow-external-refs=false" in argv


def test_digest_mismatch_is_transient_and_does_not_stage(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def run_command(argv: list[str], *, timeout: float):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    runner = OfflineOasdiffRunner(
        run_command=run_command,
        inspect_digests=lambda: ["tufin/oasdiff@sha256:deadbeef"],
        temp_root=tmp_path,
    )
    result = runner.run_changelog(baseline=b"{}", candidate=b"{}", timeout_seconds=1)
    assert result.transient is True
    assert result.stdout == ""
    assert calls == []
    assert list(tmp_path.iterdir()) == []


def test_timeout_kills_container_and_removes_workdir(tmp_path: Path) -> None:
    seen_dirs: list[Path] = []
    calls: list[list[str]] = []

    def run_command(argv: list[str], *, timeout: float):
        calls.append(argv)
        if argv[:2] == ["docker", "run"]:
            stage = Path(argv[argv.index("-v") + 1].split(":")[0])
            seen_dirs.append(stage)
            assert (stage / "baseline.json").is_file()
            assert "--network=none" in argv
            raise subprocess.TimeoutExpired(argv, timeout)
        return subprocess.CompletedProcess(argv, 0, "", "")

    runner = OfflineOasdiffRunner(
        run_command=run_command,
        inspect_digests=lambda: [IMAGE_REF],
        temp_root=tmp_path,
    )
    result = runner.run_changelog(
        baseline=b'{"a":1}', candidate=b'{"a":2}', timeout_seconds=0.1
    )
    assert result.timed_out is True
    assert result.transient is False
    assert seen_dirs
    assert not seen_dirs[0].exists()
    assert any(argv[:2] == ["docker", "kill"] for argv in calls)


def test_docker_start_exit_125_is_transient(tmp_path: Path) -> None:
    def run_command(argv: list[str], *, timeout: float):
        if argv[:2] == ["docker", "run"]:
            return subprocess.CompletedProcess(argv, 125, "leaked stdout", "start failed")
        return subprocess.CompletedProcess(argv, 0, "", "")

    runner = OfflineOasdiffRunner(
        run_command=run_command,
        inspect_digests=lambda: [IMAGE_REF],
        temp_root=tmp_path,
    )
    result = runner.run_changelog(baseline=b"{}", candidate=b"{}", timeout_seconds=1)
    assert result.transient is True
    assert result.timed_out is False
    assert result.stdout == ""
    assert result.exit_code == 125
    assert list(tmp_path.iterdir()) == []

