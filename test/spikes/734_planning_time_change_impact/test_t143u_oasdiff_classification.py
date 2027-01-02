"""Evaluation-side oasdiff classification regressions for #733 t143u.

Corrections are generalized across change categories. Scenario identifiers
are not used as expected answers. Production ADR 0021 mapping stays unchanged.
"""

from __future__ import annotations

from pathlib import Path

from poc.oasdiff_eval_scoring import evaluation_classification
from infrastructure.contract_change.classify import CompatibilityClassification


def _spec(*, description: str, params: list[dict[str, object]] | None = None, security=None):
    document = {
        "openapi": "3.0.0",
        "info": {"title": "Example", "version": "1.0.0", "description": description},
        "paths": {
            "/items": {
                "get": {
                    "description": description,
                    "parameters": params or [],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    if security is not None:
        document["components"] = {
            "securitySchemes": {"token": {"type": "apiKey", "in": "header", "name": "X-Token"}}
        }
        document["security"] = security
    return document


def test_removed_query_parameter_is_breaking_from_change_identifiers() -> None:
    classified = evaluation_classification(
        change_ids=["request-parameter-removed"],
        baseline=_spec(
            description="base",
            params=[{"name": "q", "in": "query", "schema": {"type": "string"}}],
        ),
        candidate=_spec(description="base", params=[]),
    )
    assert classified["classification"] == "breaking"
    assert classified["predicted_breaking"] is True
    assert classified["production_mapping"] == "adr_0021_unchanged"


def test_added_global_security_is_breaking_from_change_identifiers() -> None:
    classified = evaluation_classification(
        change_ids=["api-global-security-added", "api-security-component-added"],
        baseline=_spec(description="base"),
        candidate=_spec(description="base", security=[{"token": []}]),
    )
    assert classified["classification"] == "breaking"
    assert classified["predicted_breaking"] is True


def test_documentation_only_change_is_non_breaking_from_structure() -> None:
    classified = evaluation_classification(
        change_ids=[],
        baseline=_spec(description="before"),
        candidate=_spec(description="after"),
    )
    assert classified["docs_only"] is True
    assert classified["classification"] == "non_breaking"
    assert classified["predicted_breaking"] is False


def test_invalid_specifications_remain_fail_closed() -> None:
    classified = evaluation_classification(
        change_ids=["request-parameter-removed"],
        baseline=_spec(description="before"),
        candidate=_spec(description="after"),
        invalid_spec=True,
    )
    assert classified["classification"] == "unknown"
    assert classified["predicted_breaking"] is None
    assert classified["unknown"] is True


def test_security_component_alone_is_not_treated_as_breaking() -> None:
    classified = evaluation_classification(
        change_ids=["api-security-component-added"],
        baseline=_spec(description="base"),
        candidate=_spec(description="base"),
    )
    assert classified["classification"] == "non_breaking"


def test_production_adr_mapping_still_treats_warn_as_unknown() -> None:
    from infrastructure.contract_change import classify as production_classify

    assert CompatibilityClassification.UNKNOWN.value in {
        item.value for item in CompatibilityClassification
    }
    text = production_classify.__file__
    assert text is not None
    body = Path(text).read_text(encoding="utf-8")
    assert '"warn": CompatibilityClassification.UNKNOWN' in body
    assert '"info": CompatibilityClassification.NON_BREAKING' in body
