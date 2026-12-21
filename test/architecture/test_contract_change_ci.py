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


def test_adr_0021_records_engine_input_and_pairing_rules() -> None:
    adr = (REPO_ROOT / "docs/adr/0021-api-contract-change-detection.md").read_text(
        encoding="utf-8"
    )
    assert "### D19. Engine inputs, schema contract, and pairing (#738)" in adr
    assert "Lifecycle dual run" in adr
    assert "x-stability-level" in adr
    assert "x-sunset" in adr
    assert "Schema contract" in adr
    assert "jsonSchemaDialect" in adr
    assert "Engine pairing" in adr
    assert "Path templates ignore parameter names" in adr
    assert "ambiguous" in adr


def test_adr_0021_records_d12_revision_persistence_http() -> None:
    adr = (REPO_ROOT / "docs/adr/0021-api-contract-change-detection.md").read_text(
        encoding="utf-8"
    )
    assert "### D12. Revision identity and idempotency (#737)" in adr
    assert "CONTRACT_CHANGE_SQL_PATH" in adr
    assert "/api/v1/projects/{project_id}/contracts/{contract_id}/revisions" in adr
    assert "test/presentation/http/test_contract_revisions_http.py" in adr
    assert "#594" in adr
    assert "contract_revisions" in adr
    assert "comparison_pair_selections" in adr
    assert "contract_revision_normalized" in adr
    assert "change_evidence_items" in adr
    assert "one shared" in adr
    assert "`max_upload_bytes` budget" in adr
    assert "at most 64" in adr
    assert "no `Content-Length`" in adr
