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


def test_adr_0021_records_accepted_d12_identity() -> None:
    adr = (REPO_ROOT / "docs/adr/0021-api-contract-change-detection.md").read_text(
        encoding="utf-8"
    )
    assert "### D12. Revision identity and idempotency (#737)" in adr
    assert "D12 amendment" not in adr
    assert "CONTRACT_CHANGE_SQL_PATH" not in adr
    assert "/api/v1/projects/{project_id}/contracts/{contract_id}/revisions" not in adr
    assert "test/presentation/http/test_contract_revisions_http.py" not in adr
    d12 = adr.split("### D12. Revision identity and idempotency (#737)", 1)[1]
    d12 = d12.split("### D13.", 1)[0]
    assert "ComparisonPairSelection" in d12
    assert "idempotent" in d12


def test_revision_http_and_settings_path_are_deferred() -> None:
    routes = REPO_ROOT / "presentation/http/routes/contract_revisions.py"
    http_tests = REPO_ROOT / "test/presentation/http/test_contract_revisions_http.py"
    assert not routes.exists()
    assert not http_tests.exists()
    config = (REPO_ROOT / "infrastructure/config.py").read_text(encoding="utf-8")
    assert "contract_change_sql_path" not in config
    assert "CONTRACT_CHANGE_SQL_PATH" not in config
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "CONTRACT_CHANGE_SQL_PATH" not in env_example
    compose = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "CONTRACT_CHANGE_SQL_PATH" not in compose
    spec = (REPO_ROOT / "web/openapi/openapi.json").read_text(encoding="utf-8")
    assert "/contracts/{contract_id}/revisions" not in spec
    assert "/contracts/{contract_id}/selection" not in spec
