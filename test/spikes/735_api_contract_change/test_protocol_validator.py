"""PROTOCOL case minima and hash integrity (no engine accuracy from synthetics)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

SPIKE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "spikes"
    / "735-api-contract-change"
)
CASES_PATH = SPIKE_ROOT / "cases.json"
POC_DIR = SPIKE_ROOT / "poc"

sys.path.insert(0, str(POC_DIR))
from poc_core import (  # noqa: E402
    _PASSWD_LINE,
    classify_oasdiff_result,
    opaque_surface_digest,
    opaque_surfaces_differ,
)


@pytest.fixture(scope="module")
def cases_payload() -> dict:
    assert CASES_PATH.is_file(), "run scripts/generate_fixtures.py first"
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def test_at_least_50_content_distinct_pairs(cases_payload: dict) -> None:
    cases = cases_payload["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    assert len(cases) >= 50
    pairs = {(c["baseline"]["sha256"], c["candidate"]["sha256"]) for c in cases}
    assert len(pairs) >= 50


def test_bucket_and_version_minima(cases_payload: dict) -> None:
    cases = cases_payload["cases"]
    buckets = {b: sum(1 for c in cases if c["bucket"] == b) for b in {c["bucket"] for c in cases}}
    assert buckets.get("breaking", 0) >= 15
    assert buckets.get("non_breaking", 0) >= 12
    assert buckets.get("unchanged", 0) >= 5
    assert buckets.get("invalid_or_unsupported", 0) >= 10
    assert buckets.get("incomplete", 0) >= 3
    assert buckets.get("warn_only_completed", 0) >= 5
    assert buckets.get("known_engine_limit", 0) >= 5
    assert sum(1 for c in cases if c.get("openapi_family") == "openapi_3_0") >= 20
    assert sum(1 for c in cases if c.get("openapi_family") == "openapi_3_1") >= 20
    assert sum(1 for c in cases if c.get("multi_change")) >= 5


def test_fixture_hashes_match_protocol(cases_payload: dict) -> None:
    for case in cases_payload["cases"]:
        entries = [case["baseline"], case["candidate"], *case.get("referenced_files", [])]
        for entry in entries:
            path = SPIKE_ROOT / entry["path"]
            assert path.is_file(), path
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            assert digest == entry["sha256"], (case["id"], entry["path"])


def test_local_ref_cases_hash_shared_schemas(cases_payload: dict) -> None:
    local = [c for c in cases_payload["cases"] if c.get("local_ref")]
    assert len(local) >= 3
    for case in local:
        assert case.get("referenced_files"), case["id"]


def test_validate_module_separates_synthetic_section() -> None:
    text = (
        SPIKE_ROOT / "poc" / "validate_evidence.py"
    ).read_text(encoding="utf-8")
    assert "synthetic_contract_tests" in text
    assert "contributes_to_engine_metrics" in text
    assert "content-distinct" in text or "content_distinct" in text


def test_passwd_pattern_matches_yaml_shortened_form() -> None:
    classic = "root:x:0:0:root:/root:/bin/bash"
    shortened = "cannot construct !!str `root:x:...` into openapi3.Schema"
    assert _PASSWD_LINE.search(classic)
    assert _PASSWD_LINE.search(shortened)


def test_empty_diff_fingerprint_mismatch_is_unconfirmed() -> None:
    mapped = classify_oasdiff_result(
        exit_code=0,
        stdout="[]\n",
        stderr="",
        timed_out=False,
        truncated=False,
        baseline_fingerprint="aaa",
        candidate_fingerprint="bbb",
    )
    assert mapped["classification"] == "unknown"
    assert mapped["reason_code"] == "unconfirmed_change"
    assert mapped["completeness"] == "complete"
    assert mapped["change_status"] == "unknown"


def _minimal_openapi(*, extra_path: dict | None = None, servers=None) -> dict:
    paths = {
        "/items": {
            "get": {
                "parameters": [
                    {
                        "name": "q",
                        "in": "query",
                        "schema": {"type": "string"},
                        "style": "form",
                        "explode": True,
                    }
                ],
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"id": {"type": "string"}},
                                }
                            }
                        },
                    }
                },
            }
        }
    }
    if extra_path is not None:
        paths.update(extra_path)
    doc: dict = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": paths,
    }
    if servers is not None:
        doc["servers"] = servers
    return doc


def test_opaque_safe_additions_do_not_mismatch() -> None:
    """New endpoints / properties / param order must stay non-opaque."""
    base = _minimal_openapi()
    # New endpoint whose parameters set style/explode.
    with_endpoint = _minimal_openapi(
        extra_path={
            "/other": {
                "get": {
                    "parameters": [
                        {
                            "name": "x",
                            "in": "query",
                            "schema": {"type": "string"},
                            "style": "form",
                            "explode": True,
                        }
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        }
    )
    # New optional response property named ``style``.
    with_style_prop = _minimal_openapi()
    props = with_style_prop["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["style"] = {"type": "string"}
    # New optional parameter placed before one that sets style.
    with_reordered = _minimal_openapi()
    with_reordered["paths"]["/items"]["get"]["parameters"] = [
        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
        *with_reordered["paths"]["/items"]["get"]["parameters"],
    ]
    base_raw = json.dumps(base).encode()
    for cand in (with_endpoint, with_style_prop, with_reordered):
        assert opaque_surfaces_differ(base_raw, json.dumps(cand).encode()) is False
        assert opaque_surface_digest(base_raw) is not None
        assert opaque_surface_digest(json.dumps(cand).encode()) is not None


def test_opaque_shared_residual_mismatches() -> None:
    base = _minimal_openapi(servers=[{"url": "/v1"}])
    # Path-level servers change.
    path_servers = _minimal_openapi()
    path_servers["paths"]["/items"]["servers"] = [{"url": "/v2"}]
    # allowEmptyValue flip on shared param.
    empty_flip = _minimal_openapi()
    empty_flip["paths"]["/items"]["get"]["parameters"][0]["allowEmptyValue"] = False
    base_with_empty = _minimal_openapi()
    base_with_empty["paths"]["/items"]["get"]["parameters"][0]["allowEmptyValue"] = True
    # Root servers change.
    root_servers = _minimal_openapi(servers=[{"url": "/v2"}])
    base_raw = json.dumps(base).encode()
    assert opaque_surfaces_differ(base_raw, json.dumps(root_servers).encode()) is True
    assert (
        opaque_surfaces_differ(
            json.dumps(_minimal_openapi()).encode(),
            json.dumps(path_servers).encode(),
        )
        is True
    )
    assert (
        opaque_surfaces_differ(
            json.dumps(base_with_empty).encode(),
            json.dumps(empty_flip).encode(),
        )
        is True
    )


def test_opaque_covered_leaves_are_not_mismatches() -> None:
    """info.version / constraints / operationId are oasdiff-covered leaves."""
    base = _minimal_openapi()
    bumped = _minimal_openapi()
    bumped["info"]["version"] = "2"
    props = bumped["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["nick"] = {"type": "string"}
    assert opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(bumped).encode()) is False

    maxlen = _minimal_openapi()
    maxlen["paths"]["/items"]["get"]["parameters"][0]["schema"]["maxLength"] = 99
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(maxlen).encode())
        is False
    )

    op_id = _minimal_openapi()
    op_id["paths"]["/items"]["get"]["operationId"] = "listItems"
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(op_id).encode())
        is False
    )


def test_opaque_parameter_content_media_type_is_exact() -> None:
    base = _minimal_openapi()
    base["paths"]["/items"]["get"]["parameters"] = [
        {
            "name": "bodyish",
            "in": "query",
            "content": {
                "application/json": {"schema": {"type": "object"}},
            },
        }
    ]
    swapped = _minimal_openapi()
    swapped["paths"]["/items"]["get"]["parameters"] = [
        {
            "name": "bodyish",
            "in": "query",
            "content": {
                "application/xml": {"schema": {"type": "object"}},
            },
        }
    ]
    # Harmless optional property beside the media-type swap.
    props = swapped["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["nick"] = {"type": "string"}
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(swapped).encode())
        is True
    )


def test_opaque_property_named_content_is_not_a_map() -> None:
    base = _minimal_openapi()
    props = base["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    props["content"] = {"type": "object"}
    with_xml = _minimal_openapi()
    wprops = with_xml["paths"]["/items"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["properties"]
    wprops["content"] = {"type": "object", "xml": {"name": "Payload"}}
    wprops["other"] = {"type": "string"}
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(with_xml).encode())
        is True
    )


def test_opaque_components_parameters_additions_ignored() -> None:
    base = _minimal_openapi()
    base["components"] = {
        "parameters": {
            "Q": {"name": "q", "in": "query", "schema": {"type": "string"}},
        }
    }
    cand = _minimal_openapi()
    cand["components"] = {
        "parameters": {
            "Q": {"name": "q", "in": "query", "schema": {"type": "string"}},
            "Limit": {"name": "limit", "in": "query", "schema": {"type": "integer"}},
        }
    }
    cand["paths"]["/other"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    assert opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(cand).encode()) is False


def test_opaque_param_ref_resolve_before_match() -> None:
    base = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": {
            "parameters": {
                "Styled": {
                    "name": "q",
                    "in": "query",
                    "schema": {"type": "string"},
                    "style": "form",
                    "explode": True,
                }
            }
        },
        "paths": {
            "/items": {
                "get": {
                    "parameters": [{"$ref": "#/components/parameters/Styled"}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    inserted = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": base["components"],
        "paths": {
            "/items": {
                "get": {
                    "parameters": [
                        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                        {"$ref": "#/components/parameters/Styled"},
                    ],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(inserted).encode())
        is False
    )
    exploded = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "components": {
            "parameters": {
                "Styled": {
                    "name": "q",
                    "in": "query",
                    "schema": {"type": "string"},
                    "style": "form",
                    "explode": False,
                }
            }
        },
        "paths": base["paths"],
    }
    assert (
        opaque_surfaces_differ(json.dumps(base).encode(), json.dumps(exploded).encode())
        is True
    )


def test_info_plus_opaque_mismatch_is_unconfirmed() -> None:
    info_item = [
        {
            "id": "response-optional-property-added",
            "text": "added optional property",
            "level": 1,
            "operation": "GET",
            "path": "/items/0",
        }
    ]
    mapped = classify_oasdiff_result(
        exit_code=0,
        stdout=json.dumps(info_item),
        stderr="",
        timed_out=False,
        truncated=False,
        baseline_fingerprint="aaa",
        candidate_fingerprint="bbb",
        baseline_opaque="opaque-a",
        candidate_opaque="opaque-b",
    )
    assert mapped["classification"] == "unknown"
    assert mapped["reason_code"] == "unconfirmed_change"
    assert mapped["change_status"] == "unknown"
    assert mapped["changes"]


def test_validate_evidence_passes_on_committed_artifacts(tmp_path: Path) -> None:
    """CI guard: committed evidence must keep PROTOCOL gates green.

    Writes the recomputed report to ``tmp_path`` so a wrong committed
    ``gate_report.json`` is not silently rewritten. Asserts the committed
    report matches the validator output.
    """
    validate_path = SPIKE_ROOT / "poc" / "validate_evidence.py"
    committed = SPIKE_ROOT / "evidence" / "gate_report.json"
    assert validate_path.is_file()
    assert committed.is_file(), "committed gate_report.json is required"
    committed_report = json.loads(committed.read_text(encoding="utf-8"))
    sys.path.insert(0, str(POC_DIR))
    import validate_evidence as ve  # noqa: E402

    out_path = tmp_path / "gate_report.json"
    code = ve.main(report_path=out_path)
    assert code == 0, "validate_evidence.py must exit 0 on committed evidence"
    recomputed = json.loads(out_path.read_text(encoding="utf-8"))
    assert recomputed == committed_report
