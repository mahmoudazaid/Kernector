"""CI and port contracts for the production oasdiff adapter."""

from __future__ import annotations

from pathlib import Path

from domain.contract_change.ports import ContractChangeSource

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_python_ci_prepuls_pin_and_enables_engine_suite() -> None:
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert (
        "docker pull tufin/oasdiff@sha256:"
        "7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456"
        in workflow
    )
    assert 'OASDIFF_INTEGRATION: "1"' in workflow


def test_change_source_timeout_is_documented_as_durable() -> None:
    doc = ContractChangeSource.compare.__doc__ or ""
    assert "timeout" in doc
    assert "durable" in doc
