"""Deterministic oasdiff mapper precedence (ADR 0021)."""

from __future__ import annotations

import json
import time

from domain.contract_change.models import (
    ChangeCategory,
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    UnknownReasonCode,
)
from infrastructure.contract_change.category_map import change_category
from infrastructure.contract_change.classify import (
    classify_oasdiff_result,
    merge_lifecycle_stdout,
)
from infrastructure.contract_change.coverage import coverage_status


def _map(**overrides: object):
    payload: dict[str, object] = {
        "exit_code": 0,
        "stdout": "[]",
        "stderr": "",
        "timed_out": False,
        "truncated": False,
        "transient": False,
        "baseline_fingerprint": "same",
        "candidate_fingerprint": "same",
        "opaque_mismatch": False,
    }
    payload.update(overrides)
    return classify_oasdiff_result(**payload)  # type: ignore[arg-type]


def test_err_item_is_breaking_and_categorized() -> None:
    stdout = json.dumps(
        [
            {
                "id": "api-path-removed-without-deprecation",
                "text": "removed GET /items",
                "level": 3,
                "operation": "GET",
                "path": "/items",
            }
        ]
    )
    result = _map(exit_code=1, stdout=stdout, candidate_fingerprint="other")
    assert result.durable is True
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.BREAKING
    assert result.evidence.changes[0].category is ChangeCategory.ENDPOINT_REMOVED
    assert result.evidence.engine_name == "oasdiff"
    assert result.evidence.detector == "oasdiff@1.44.0"


def test_info_only_with_opaque_match_is_non_breaking_despite_fingerprint() -> None:
    stdout = json.dumps(
        [{"id": "endpoint-added", "text": "added GET /next", "level": 1, "operation": "GET", "path": "/next"}]
    )
    result = _map(stdout=stdout, candidate_fingerprint="different", opaque_mismatch=False)
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.NON_BREAKING
    assert result.evidence.change_status is ChangeStatus.CHANGED


def test_info_only_with_opaque_mismatch_is_unknown() -> None:
    stdout = json.dumps(
        [{"id": "endpoint-added", "text": "added GET /next", "level": 1, "operation": "GET", "path": "/next"}]
    )
    result = _map(stdout=stdout, candidate_fingerprint="different", opaque_mismatch=True)
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN
    assert result.evidence.reason_code is UnknownReasonCode.UNCONFIRMED_CHANGE


def test_empty_diff_fingerprint_mismatch_is_unknown() -> None:
    result = _map(candidate_fingerprint="other", opaque_mismatch=False)
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN
    assert result.evidence.classification is not CompatibilityClassification.NON_BREAKING


def test_empty_diff_equal_fingerprints_is_unchanged() -> None:
    result = _map()
    assert result.evidence is not None
    assert result.evidence.change_status is ChangeStatus.UNCHANGED


def test_warn_without_err_is_unknown() -> None:
    stdout = json.dumps([{"id": "something-warn", "text": "check this", "level": 2}])
    result = _map(stdout=stdout)
    assert result.evidence is not None
    assert result.evidence.reason_code is UnknownReasonCode.UNCONFIRMED_CHANGE
    assert result.evidence.completeness is Completeness.COMPLETE


def test_timeout_with_err_preserves_breaking() -> None:
    stdout = json.dumps(
        [{"id": "response-success-status-removed", "text": "removed 200", "level": 3, "operation": "GET", "path": "/items"}]
    )
    result = _map(exit_code=137, stdout=stdout, timed_out=True, candidate_fingerprint="other")
    assert result.durable is True
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.BREAKING
    assert result.evidence.completeness is Completeness.INCOMPLETE


def test_timeout_without_err_is_durable_unknown() -> None:
    result = _map(exit_code=137, stdout="", timed_out=True)
    assert result.durable is True
    assert result.retryable is False
    assert result.evidence is not None
    assert result.evidence.reason_code is UnknownReasonCode.INCOMPLETE_COMPARISON


def test_transient_spawn_does_not_produce_evidence() -> None:
    result = _map(exit_code=None, stdout="", transient=True, transient_message="docker missing")
    assert result.durable is False
    assert result.retryable is True
    assert result.evidence is None


def test_malformed_json_is_comparison_failed() -> None:
    result = _map(exit_code=0, stdout="not-json")
    assert result.evidence is not None
    assert result.evidence.reason_code is UnknownReasonCode.COMPARISON_FAILED
    assert result.evidence.changes == ()


def test_coverage_miss_blocks_non_breaking() -> None:
    result = _map(coverage_miss=True)
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN
    assert "coverage_matrix_miss" in result.evidence.comparison_limitations


def test_unmapped_change_id_is_unknown_category() -> None:
    assert change_category("not-a-real-oasdiff-id") is ChangeCategory.UNKNOWN


def test_absent_keyword_location_is_unknown_path() -> None:
    assert coverage_status("enum", "response_header_schema") == "unreported"
    assert coverage_status("type", "response_body_schema") == "covered"
    assert coverage_status("made-up-keyword", "nowhere") == "unknown"


def test_docker_start_failures_are_transient() -> None:
    result = _map(exit_code=125, stdout="", transient=False)
    assert result.durable is False
    assert result.retryable is True
    assert result.evidence is None


def test_truncated_json_salvages_complete_err_as_breaking_incomplete() -> None:
    stdout = (
        '[{"id":"response-property-type-changed",'
        '"text":"the `id` response\'s property `type` changed from `string` to `integer`",'
        '"level":3,"operation":"GET","path":"/items/0"},{"id":"unterminated"'
    )
    result = _map(
        exit_code=1,
        stdout=stdout,
        truncated=True,
        candidate_fingerprint="other",
    )
    assert result.durable is True
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.BREAKING
    assert result.evidence.completeness is Completeness.INCOMPLETE
    assert result.evidence.reason_code is None
    assert result.evidence.changes[0].change_id == "response-property-type-changed"


def test_real_engine_text_fills_field_path_and_from_to() -> None:
    stdout = json.dumps(
        [
            {
                "id": "response-property-type-changed",
                "text": (
                    "the `id` response's property `type` changed from "
                    "`string` to `integer` for status `200`"
                ),
                "level": 3,
                "operation": "GET",
                "path": "/items/0",
            }
        ]
    )
    result = _map(exit_code=1, stdout=stdout, candidate_fingerprint="other")
    assert result.evidence is not None
    item = result.evidence.changes[0]
    assert item.field_path == "/items/0.id"
    assert item.previous_value == "string"
    assert item.new_value == "integer"


def test_opaque_limit_is_not_reported_as_a_mismatch() -> None:
    result = _map(opaque_mismatch=None, candidate_fingerprint="other")
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN
    assert "opaque_surface_limit" in result.evidence.comparison_limitations
    assert "opaque_surface_mismatch" not in result.evidence.comparison_limitations


def test_empty_engine_values_do_not_crash_and_paths_follow_the_rule_family() -> None:
    stdout = json.dumps(
        [
            {
                "id": "request-parameter-default-value-changed",
                "text": (
                    "for the `query` request parameter `q`, default value was "
                    "changed from `` to `a`"
                ),
                "level": 1,
                "operation": "GET",
                "path": "/a",
            },
            {
                "id": "request-parameter-enum-value-removed",
                "text": "removed the enum value `b` from the `query` request parameter `q`",
                "level": 3,
                "operation": "GET",
                "path": "/a",
            },
            {
                "id": "request-property-enum-value-removed",
                "text": "removed the enum value `b` of the request property `x`",
                "level": 3,
                "operation": "POST",
                "path": "/a",
            },
            {
                "id": "request-property-min-length-increased",
                "text": (
                    "the `x` request property's minLength was increased from `3` to `5`"
                ),
                "level": 3,
                "operation": "POST",
                "path": "/a",
            },
            {
                "id": "api-version-changed",
                "text": "the API version changed from `1.0.0` to `2.0.0`",
                "level": 1,
                "section": "info",
            },
            {
                "id": "request-body-min-properties-set",
                "text": "the request's body minProperties was set to `2`",
                "level": 3,
                "operation": "POST",
                "path": "/a",
            },
        ]
    )
    result = _map(exit_code=1, stdout=stdout, candidate_fingerprint="other")
    assert result.evidence is not None
    items = {item.change_id: item for item in result.evidence.changes}
    default = items["request-parameter-default-value-changed"]
    assert default.previous_value is None
    assert default.new_value == "a"
    assert default.field_path == "/a.q"
    assert items["request-parameter-enum-value-removed"].field_path == "/a.q"
    assert items["request-property-enum-value-removed"].field_path == "/a.x"
    increased = items["request-property-min-length-increased"]
    assert increased.field_path == "/a.x"
    assert increased.previous_value == "3"
    assert increased.new_value == "5"
    version = items["api-version-changed"]
    assert version.field_path == "info.version"
    assert version.previous_value == "1.0.0"
    assert version.new_value == "2.0.0"
    assert items["request-body-min-properties-set"].field_path == "/a"


def test_response_property_add_and_remove_texts_keep_the_field_path() -> None:
    stdout = json.dumps(
        [
            {
                "id": "response-optional-property-added",
                "text": (
                    "added the optional property `y` to the response with the "
                    "`200` status"
                ),
                "level": 1,
                "operation": "GET",
                "path": "/a",
            },
            {
                "id": "response-optional-property-removed",
                "text": (
                    "removed the optional property `y` from the response with "
                    "the `200` status"
                ),
                "level": 1,
                "operation": "GET",
                "path": "/a",
            },
            {
                "id": "response-required-property-added",
                "text": (
                    "added the required property `y` to the response with the "
                    "`200` status"
                ),
                "level": 1,
                "operation": "GET",
                "path": "/a",
            },
            {
                "id": "response-required-property-removed",
                "text": (
                    "removed the required property `y` from the response with "
                    "the `200` status"
                ),
                "level": 3,
                "operation": "GET",
                "path": "/a",
            },
        ]
    )
    result = _map(exit_code=1, stdout=stdout, candidate_fingerprint="other")
    assert result.evidence is not None
    items = {item.change_id: item for item in result.evidence.changes}
    for change_id in items:
        assert items[change_id].field_path == "/a.y"


def test_coverage_miss_is_checked_before_non_breaking() -> None:
    stdout = json.dumps(
        [{"id": "endpoint-added", "text": "added GET /next", "level": 1, "operation": "GET", "path": "/next"}]
    )
    result = _map(
        stdout=stdout,
        candidate_fingerprint="different",
        opaque_mismatch=False,
        coverage_miss=True,
    )
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN
    assert "coverage_matrix_miss" in result.evidence.comparison_limitations


def test_negative_exit_code_is_treated_as_signal_without_stdout() -> None:
    result = _map(exit_code=-9, stdout="[]", candidate_fingerprint="different")
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN
    assert result.evidence.completeness is Completeness.INCOMPLETE
    assert result.evidence.reason_code is UnknownReasonCode.INCOMPLETE_COMPARISON


def _sunset_note(path: str, change_id: str = "response-property-deprecated-with-sunset") -> dict:
    return {
        "id": change_id,
        "text": "response property `fax` deprecated with sunset date `2099-01-01`",
        "level": 1,
        "operation": "GET",
        "path": path,
    }


def test_lifecycle_merge_drops_second_run_deprecation_on_ordinary_operations() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {"title": "t", "version": "1"},
            "paths": {"/keep": {"get": {"responses": {"200": {"description": "ok"}}}}},
            "webhooks": {
                "item": {
                    "post": {
                        "deprecated": True,
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    note = {
        "id": "endpoint-deprecated-with-sunset",
        "text": "endpoint deprecated with sunset date `2099-01-01`",
        "level": 1,
        "operation": "POST",
        "path": "webhook:item",
    }
    merged = merge_lifecycle_stdout("[]", json.dumps([note]), baseline_raw=baseline)
    assert json.loads(merged or "null") == []


def test_lifecycle_merge_keeps_new_alpha_property_deprecation() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "x-stability-level": "alpha",
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    note = {
        "id": "response-property-deprecated",
        "text": "response property `fax` deprecated",
        "level": 1,
        "operation": "GET",
        "path": "/items",
    }
    merged = merge_lifecycle_stdout("[]", json.dumps([note]), baseline_raw=baseline)
    assert json.loads(merged or "null") == [note]


def test_lifecycle_merge_drops_already_deprecated_alpha_endpoint_note() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "x-stability-level": "alpha",
                        "deprecated": True,
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    note = {
        "id": "endpoint-deprecated-with-sunset",
        "text": "endpoint deprecated with sunset date `2099-01-01`",
        "level": 1,
        "operation": "GET",
        "path": "/items",
    }
    merged = merge_lifecycle_stdout("[]", json.dumps([note]), baseline_raw=baseline)
    assert json.loads(merged or "null") == []


def test_lifecycle_merge_keeps_deprecation_when_stability_decreases() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {"responses": {"200": {"description": "ok"}}},
                }
            },
        }
    ).encode("utf-8")
    first = {
        "id": "api-stability-decreased",
        "text": "endpoint stability level decreased from `stable` to `alpha`",
        "level": 3,
        "operation": "GET",
        "path": "/items",
    }
    note = {
        "id": "endpoint-deprecated",
        "text": "endpoint deprecated",
        "level": 1,
        "operation": "GET",
        "path": "/items",
    }
    merged = merge_lifecycle_stdout(
        json.dumps([first]), json.dumps([note]), baseline_raw=baseline
    )
    assert json.loads(merged or "null") == [first, note]


def test_lifecycle_merge_keeps_parameter_deprecation_when_stability_is_invalid() -> None:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "parameters": [
                            {
                                "name": "q",
                                "in": "query",
                                "schema": {"type": "string"},
                            }
                        ],
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    first = {
        "id": "api-invalid-stability-level",
        "text": "stability level `\"nope\"` is not one of `draft`, `alpha`, `beta` or `stable`",
        "level": 3,
        "operation": "GET",
        "path": "/items",
    }
    note = {
        "id": "request-parameter-deprecated",
        "text": "`query` request parameter `q` was deprecated",
        "level": 1,
        "operation": "GET",
        "path": "/items",
    }
    merged = merge_lifecycle_stdout(
        json.dumps([first]), json.dumps([note]), baseline_raw=baseline
    )
    assert json.loads(merged or "null") == [first, note]


def test_lifecycle_merge_of_many_second_run_notes_stays_bounded() -> None:
    schemas = {
        f"S{index}": {
            "type": "object",
            "properties": {
                "fax": {"type": "string", "deprecated": True},
                "next": {"$ref": f"#/components/schemas/S{(index + 1) % 400}"},
            },
        }
        for index in range(400)
    }
    paths = {
        f"/p{index}": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": f"#/components/schemas/S{index % 400}"
                                }
                            }
                        },
                    }
                }
            }
        }
        for index in range(400)
    }
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {"schemas": schemas},
        }
    ).encode("utf-8")
    notes = [_sunset_note(f"/p{index}") for index in range(400)]
    started = time.process_time()
    merged = merge_lifecycle_stdout("[]", json.dumps(notes), baseline_raw=baseline)
    elapsed = time.process_time() - started
    assert json.loads(merged or "null") == []
    assert elapsed < 0.15


def test_negative_exit_code_keeps_breaking_items_and_marks_incomplete() -> None:
    stdout = json.dumps(
        [
            {
                "id": "api-path-removed-without-deprecation",
                "text": "removed GET /items",
                "level": 3,
                "operation": "GET",
                "path": "/items",
            }
        ]
    )
    result = _map(exit_code=-9, stdout=stdout, candidate_fingerprint="different")
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.BREAKING
    assert result.evidence.completeness is Completeness.INCOMPLETE
    assert any(
        item.classification is CompatibilityClassification.BREAKING
        for item in result.evidence.changes
    )

