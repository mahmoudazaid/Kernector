"""Pinned oasdiff image integration.

Local runs skip when the digest is not present. CI must set
``OASDIFF_INTEGRATION=1`` after pre-pulling the pin; a missing image then
fails this suite instead of skipping.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from domain.contract_change.models import CompatibilityClassification
from infrastructure.contract_change.oasdiff_change_source import OasdiffContractChangeSource
from infrastructure.contract_change.profile import APPROVED_DIGEST, IMAGE_REF
from infrastructure.contract_change.runner import OfflineOasdiffRunner, build_docker_argv
from test.domain.contract_change.conftest import make_document, make_spec

pytestmark = pytest.mark.oasdiff_engine


def _image_present() -> bool:
    if shutil.which("docker") is None:
        return False
    completed = subprocess.run(
        ["docker", "image", "inspect", IMAGE_REF, "--format", "{{json .RepoDigests}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and APPROVED_DIGEST in completed.stdout


@pytest.fixture(scope="module", autouse=True)
def _require_pinned_image() -> None:
    if _image_present():
        return
    if os.environ.get("OASDIFF_INTEGRATION") == "1":
        pytest.fail(
            "OASDIFF_INTEGRATION=1 but the pinned image is missing. "
            f"CI must pre-pull {IMAGE_REF} (--pull=never is used at compare time)."
        )
    pytest.skip(
        "pinned oasdiff image is not present locally; CI sets OASDIFF_INTEGRATION=1"
    )


def _openapi(paths: dict) -> bytes:
    return json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
        }
    ).encode("utf-8")


def _production_flags(stage_dir: Path, *, name: str) -> list[str]:
    argv = build_docker_argv(stage_dir=stage_dir, name=name)
    image_index = argv.index(IMAGE_REF)
    return argv[2:image_index]


def test_pinned_image_reports_removed_path_as_breaking() -> None:
    baseline = make_spec(
        make_document(
            _openapi({"/items": {"get": {"responses": {"200": {"description": "ok"}}}}})
        )
    )
    candidate = make_spec(make_document(_openapi({})))
    evidence = OasdiffContractChangeSource(
        OfflineOasdiffRunner(), timeout_seconds=30
    ).compare(baseline=baseline, candidate=candidate)
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.engine_name == "oasdiff"
    assert evidence.engine_version == "1.44.0"
    assert any(item.classification is CompatibilityClassification.BREAKING for item in evidence.changes)


def test_runner_argv_enforces_network_none_and_pull_never() -> None:
    argv = build_docker_argv(stage_dir=Path("/tmp/stage"), name="probe")
    assert "--network=none" in argv
    assert "--pull=never" in argv
    assert "--open" not in argv
    assert IMAGE_REF in argv
    assert any(part.startswith("@sha256:") or "@sha256:" in part for part in (IMAGE_REF,))


def test_container_cannot_read_host_path_outside_staged_volume(tmp_path: Path) -> None:
    """Probe filesystem confinement using production docker flags."""
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "probe.txt").write_text("visible", encoding="utf-8")
    secret = tmp_path / "host-secret.txt"
    secret.write_text("secret", encoding="utf-8")
    flags = _production_flags(stage, name="kernector-oasdiff-confine")
    assert "--network=none" in flags
    assert "--pull=never" in flags
    assert "--read-only" in flags
    completed = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *flags,
            "--entrypoint",
            "sh",
            IMAGE_REF,
            "-c",
            f"test -r /fixtures/probe.txt && test ! -r {secret.as_posix()!r}",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr



def test_container_network_mode_is_none() -> None:
    name = "kernector-oasdiff-netprobe"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    try:
        start = subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                name,
                "--pull=never",
                "--network=none",
                "--entrypoint",
                "sleep",
                IMAGE_REF,
                "30",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if start.returncode != 0:
            if os.environ.get("OASDIFF_INTEGRATION") == "1":
                pytest.fail(f"could not start probe container: {start.stderr}")
            pytest.skip(f"could not start probe container: {start.stderr}")
        inspect = subprocess.run(
            ["docker", "inspect", "-f", "{{.HostConfig.NetworkMode}}", name],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        assert inspect.returncode == 0
        assert inspect.stdout.strip() == "none"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
