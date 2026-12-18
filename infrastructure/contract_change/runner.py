"""Offline, digest-pinned oasdiff Docker runner (ADR 0021).

The image is invoked by digest only. Compare never pulls. The container
network is ``none``. A wall-clock timeout kills the container, and the
staged workdir is removed afterwards.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from infrastructure.contract_change.profile import APPROVED_DIGEST, IMAGE_REF

_MAX_STDOUT_CHARS = 1_000_000
_DOCKER_START_FAILURES = frozenset({125, 126, 127})


@dataclass(frozen=True, slots=True)
class EngineRun:
    """One engine invocation. Transient runs have no verified findings."""

    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool
    transient: bool
    transient_message: str | None = None


class DockerRunner(Protocol):
    """Run changelog comparison. Tests inject a fake."""

    def run_changelog(
        self, *, baseline: bytes, candidate: bytes, timeout_seconds: float
    ) -> EngineRun:
        """Compare staged baseline and candidate bytes."""
        ...


def build_docker_argv(*, stage_dir: Path, name: str) -> list[str]:
    """Argv for one offline changelog run. No registry pull and no network."""
    return [
        "docker",
        "run",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges",
        "--memory=512m",
        "--cpus=1",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-v",
        f"{stage_dir}:/fixtures:ro",
        IMAGE_REF,
        "changelog",
        "/fixtures/baseline.json",
        "/fixtures/candidate.json",
        "-f",
        "json",
        "--fail-on",
        "ERR",
        "--allow-external-refs=false",
    ]


class OfflineOasdiffRunner:
    """Docker runner that refuses digest drift and cleans up temp files."""

    def __init__(
        self,
        *,
        run_command=None,
        inspect_digests=None,
        temp_root: Path | None = None,
    ) -> None:
        self._run_command = run_command or _subprocess_run
        self._inspect_digests = inspect_digests or _inspect_repo_digests
        self._temp_root = temp_root

    def run_changelog(
        self, *, baseline: bytes, candidate: bytes, timeout_seconds: float
    ) -> EngineRun:
        try:
            digests = self._inspect_digests()
        except Exception as exc:
            return EngineRun(
                exit_code=None,
                stdout="",
                stderr="",
                timed_out=False,
                truncated=False,
                transient=True,
                transient_message=f"image inspect failed: {exc}",
            )
        if not _digest_matches(digests):
            return EngineRun(
                exit_code=None,
                stdout="",
                stderr="",
                timed_out=False,
                truncated=False,
                transient=True,
                transient_message="pinned image digest is not present locally",
            )
        stage = Path(tempfile.mkdtemp(prefix="oasdiff-", dir=self._temp_root))
        name = f"kernector-oasdiff-{uuid.uuid4().hex}"
        try:
            (stage / "baseline.json").write_bytes(baseline)
            (stage / "candidate.json").write_bytes(candidate)
            argv = build_docker_argv(stage_dir=stage, name=name)
            if "--open" in argv or "--network=none" not in argv or "--pull=never" not in argv:
                return EngineRun(
                    exit_code=None,
                    stdout="",
                    stderr="",
                    timed_out=False,
                    truncated=False,
                    transient=True,
                    transient_message="refusing unsafe docker argv",
                )
            try:
                completed = self._run_command(argv, timeout=timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                _kill_container(name, self._run_command)
                stdout = _text(exc.stdout)
                stderr = _text(exc.stderr)
                truncated = len(stdout) > _MAX_STDOUT_CHARS
                return EngineRun(
                    exit_code=None,
                    stdout=stdout[:_MAX_STDOUT_CHARS],
                    stderr=stderr[:_MAX_STDOUT_CHARS],
                    timed_out=True,
                    truncated=truncated,
                    transient=False,
                )
            except OSError as exc:
                return EngineRun(
                    exit_code=None,
                    stdout="",
                    stderr="",
                    timed_out=False,
                    truncated=False,
                    transient=True,
                    transient_message=f"could not spawn docker: {exc}",
                )
            stdout = _text(completed.stdout)
            stderr = _text(completed.stderr)
            truncated = len(stdout) > _MAX_STDOUT_CHARS
            start_failed = completed.returncode in _DOCKER_START_FAILURES
            return EngineRun(
                exit_code=completed.returncode,
                stdout="" if start_failed else stdout[:_MAX_STDOUT_CHARS],
                stderr=stderr[:_MAX_STDOUT_CHARS],
                timed_out=False,
                truncated=False if start_failed else truncated,
                transient=start_failed,
                transient_message=(
                    f"docker start failed with exit {completed.returncode}"
                    if start_failed
                    else None
                ),
            )
        finally:
            _kill_container(name, self._run_command)
            shutil.rmtree(stage, ignore_errors=True)


def _digest_matches(digests: list[str]) -> bool:
    needle = f"@{APPROVED_DIGEST}"
    return any(item.endswith(needle) or item == APPROVED_DIGEST for item in digests)


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _subprocess_run(argv: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _inspect_repo_digests() -> list[str]:
    completed = subprocess.run(
        ["docker", "image", "inspect", IMAGE_REF, "--format", "{{json .RepoDigests}}"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if completed.returncode != 0:
        raise OSError(completed.stderr.strip() or "docker image inspect failed")
    import json

    payload = json.loads(completed.stdout or "[]")
    if not isinstance(payload, list):
        return []
    return [str(item) for item in payload]


def _kill_container(name: str, run_command) -> None:
    for argv in (["docker", "kill", name], ["docker", "rm", "-f", name]):
        try:
            run_command(argv, timeout=5)
        except Exception:
            continue
