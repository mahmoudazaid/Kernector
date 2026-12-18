"""Generated coverage matrix is the production source of truth."""

from __future__ import annotations

import json
from pathlib import Path

from infrastructure.contract_change.category_map import _EXACT, change_category
from infrastructure.contract_change.coverage import coverage_status, covered_pairs
from infrastructure.contract_change.delta import coverage_miss_for_specs
from infrastructure.contract_change.profile import COMPARISON_PROFILE_ID, COVERAGE_MATRIX_ID
from domain.contract_change.models import ChangeCategory

_MATRIX = Path(__file__).resolve().parents[3] / "infrastructure/contract_change/coverage_matrix.json"
_IDS = Path(__file__).resolve().parent / "changelog_check_ids.json"


def test_production_coverage_module_does_not_read_the_spike() -> None:
    source = (
        Path(__file__).resolve().parents[3]
        / "infrastructure/contract_change/coverage.py"
    ).read_text(encoding="utf-8")
    assert "735_api_contract_change" not in source
    assert "opaque_unreported_cases" not in source
    payload = json.loads(_MATRIX.read_text(encoding="utf-8"))
    assert payload["matrix_id"] == COVERAGE_MATRIX_ID
    assert payload["covered"]
    assert payload["unreported"]
    assert ("path", "added") in covered_pairs()


def test_unparseable_specs_are_a_coverage_miss() -> None:
    assert coverage_miss_for_specs(b"not-json", b"{}") is True


def test_unknown_changed_pair_is_a_coverage_miss(monkeypatch) -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {"type": "string"}
                                    }
                                },
                            }
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    candidate = baseline.replace(b'"type": "string"', b'"type": "integer"')
    assert coverage_status("type", "response_body_schema") == "covered"
    assert coverage_miss_for_specs(baseline, candidate) is False
    monkeypatch.setattr(
        "infrastructure.contract_change.delta.coverage_status",
        lambda keyword, location: "unknown",
    )
    assert coverage_miss_for_specs(baseline, candidate) is True


def test_mapped_category_ids_exist_in_pinned_changelog() -> None:
    ids = {row["id"] for row in json.loads(_IDS.read_text(encoding="utf-8"))}
    missing = sorted(change_id for change_id in _EXACT if change_id not in ids)
    assert missing == []
    assert change_category("endpoint-added") is ChangeCategory.ENDPOINT_ADDED
    assert change_category("request-property-type-changed") is ChangeCategory.TYPE_FORMAT
    assert (
        change_category("request-property-became-required")
        is ChangeCategory.REQUIRED_OPTIONAL
    )
    assert (
        change_category("request-parameter-enum-value-removed")
        is ChangeCategory.PARAMETER_VALIDATION
    )
    assert (
        change_category("api-security-anonymous-access-removed")
        is ChangeCategory.AUTH_SECURITY
    )
    assert "api-path-added" not in ids
    for change_id in (
        "request-property-type-changed",
        "request-property-became-required",
        "request-parameter-enum-value-removed",
        "api-security-anonymous-access-removed",
        "endpoint-added",
    ):
        assert change_id in ids


def test_profile_id_includes_normalizer_and_coverage() -> None:
    assert COMPARISON_PROFILE_ID.endswith("+normalizer.v1+opaque_unreported.v1")
    assert "mapper.v1+opaque.v1" in COMPARISON_PROFILE_ID
