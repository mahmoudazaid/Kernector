#!/usr/bin/env python3
"""Generate ≥50 distinct labelled OpenAPI fixture pairs for #735 PoC.

Writes fixtures under ../fixtures and cases.json. Gold labels are fixed before
any scoring run. Re-running is deterministic.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SPIKE_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = SPIKE_ROOT / "fixtures"
CASES_PATH = SPIKE_ROOT / "cases.json"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    path.write_bytes(data)
    return _sha256_bytes(data)


def _base_paths(version: str, n_ops: int = 8) -> dict:
    paths: dict = {}
    for i in range(n_ops):
        paths[f"/items/{i}"] = {
            "get": {
                "operationId": f"getItem{i}",
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": f"#/components/schemas/Item{i}"}
                            }
                        },
                    }
                },
            }
        }
    schemas = {
        f"Item{i}": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "name": {"type": "string"},
            },
        }
        for i in range(n_ops)
    }
    doc = {
        "openapi": version,
        "info": {"title": "Sample API", "version": "1.0.0"},
        "paths": paths,
        "components": {"schemas": schemas},
    }
    return doc


def _dump(doc: dict, *, compact: bool = False) -> str:
    if compact:
        return json.dumps(doc, separators=(",", ":"), sort_keys=True) + "\n"
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def _file_entry(path: Path, sha: str) -> dict:
    return {"path": str(path.relative_to(SPIKE_ROOT)), "sha256": sha}


def _clone(doc: dict) -> dict:
    return json.loads(json.dumps(doc))


def main() -> None:
    cases: list[dict] = []
    FIXTURES.mkdir(parents=True, exist_ok=True)

    # --- breaking (15): include ≥5 multi-change; mix 3.0 / 3.1 ---
    for idx in range(15):
        ver = "3.0.3" if idx < 8 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"breaking_{idx:02d}"
        base = _base_paths(ver)
        cand = _clone(base)
        gold_items: list[dict] = []
        multi = idx < 5
        # Always remove at least one operation (breaking).
        removed = cand["paths"].pop(f"/items/{idx % 8}", None)
        assert removed is not None
        gold_items.append(
            {
                "change_id": f"{case_id}_rm_op",
                "location": f"/paths/~1items~1{idx % 8}/get",
                "classification": "breaking",
            }
        )
        if multi:
            # Additional distinct path removals → one ERR each (stable vs property side-effects).
            other_path = (idx + 1) % 8
            if other_path == idx % 8:
                other_path = (other_path + 1) % 8
            assert cand["paths"].pop(f"/items/{other_path}", None) is not None
            gold_items.append(
                {
                    "change_id": f"{case_id}_rm_op_2",
                    "location": f"/paths/~1items~1{other_path}/get",
                    "classification": "breaking",
                }
            )
            if idx < 3:
                third = (idx + 2) % 8
                if third in {idx % 8, other_path}:
                    third = (third + 1) % 8
                assert cand["paths"].pop(f"/items/{third}", None) is not None
                gold_items.append(
                    {
                        "change_id": f"{case_id}_rm_op_3",
                        "location": f"/paths/~1items~1{third}/get",
                        "classification": "breaking",
                    }
                )
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "breaking",
                "openapi_family": oas_label,
                "expected_classification": "breaking",
                "expected_change_status": "changed",
                "expected_completeness": "complete",
                "multi_change": multi,
                "gold_items": gold_items,
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
            }
        )

    # --- non_breaking changed (12) ---
    for idx in range(12):
        ver = "3.0.3" if idx < 6 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"non_breaking_{idx:02d}"
        base = _base_paths(ver)
        cand = _clone(base)
        cand["info"]["description"] = f"Updated description {idx}"
        # optional property addition is typically non-breaking
        cand["components"]["schemas"][f"Item{idx % 8}"]["properties"][
            f"extra_{idx}"
        ] = {"type": "string"}
        gold_items = [
            {
                "change_id": f"{case_id}_desc",
                "location": "/info/description",
                "classification": "non_breaking",
            },
            {
                "change_id": f"{case_id}_opt_prop",
                "location": f"/components/schemas/Item{idx % 8}",
                "classification": "non_breaking",
            },
        ]
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "non_breaking",
                "openapi_family": oas_label,
                "expected_classification": "non_breaking",
                "expected_change_status": "changed",
                "expected_completeness": "complete",
                "multi_change": False,
                "gold_items": gold_items,
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
            }
        )

    # --- unchanged (5) ---
    for idx in range(5):
        ver = "3.0.3" if idx < 3 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"unchanged_{idx:02d}"
        base = _base_paths(ver, n_ops=4)
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        text = _dump(base)
        b_hash = _write(b_path, text)
        c_hash = _write(c_path, text)
        cases.append(
            {
                "id": case_id,
                "bucket": "unchanged",
                "openapi_family": oas_label,
                "expected_classification": "non_breaking",
                "expected_change_status": "unchanged",
                "expected_completeness": "complete",
                "multi_change": False,
                "gold_items": [],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
            }
        )

    # --- invalid_or_unsupported (10) ---
    # Reason codes follow ADR 0021 D5 (parse/invalid → comparison_failed;
    # unsupported version → unsupported_version; Swagger 2.0 →
    # conversion_required → unsupported_feature).
    invalid_specs = [
        ("invalid_yaml", "not: [unterminated", "comparison_failed"),
        (
            "unsupported_version",
            json.dumps({"openapi": "4.0.0", "info": {"title": "x", "version": "1"}, "paths": {}}),
            "unsupported_version",
        ),
        (
            "swagger2_raw",
            json.dumps(
                {
                    "swagger": "2.0",
                    "info": {"title": "s", "version": "1"},
                    "paths": {"/a": {"get": {"responses": {"200": {"description": "ok"}}}}},
                }
            ),
            "unsupported_feature",
        ),
        (
            "parse_error_json",
            "{openapi: not-json",
            "comparison_failed",
        ),
        (
            # Unsupported version with paths identical to the baseline: the
            # engine alone reports no changes, so only the precheck keeps this
            # out of non_breaking/unchanged.
            "unsupported_version_same_paths",
            _dump({**_base_paths("3.0.3", n_ops=2), "openapi": "4.0.0"}),
            "unsupported_version",
        ),
    ]
    for name, body, reason in invalid_specs:
        case_id = name
        # Use as candidate against a valid baseline for compare mode, or validate-only.
        base = _base_paths("3.0.3", n_ops=2)
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, body if body.endswith("\n") else body + "\n")
        cases.append(
            {
                "id": case_id,
                "bucket": "invalid_or_unsupported",
                "openapi_family": "invalid",
                "expected_classification": "unknown",
                "expected_change_status": "unknown",
                "expected_completeness": "complete",
                "expected_reason_code": reason,
                "multi_change": False,
                "gold_items": [],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
                "never_non_breaking": True,
            }
        )

    # external $ref malicious
    case_id = "external_ref"
    base = _base_paths("3.1.0", n_ops=2)
    cand = _clone(base)
    cand["paths"]["/ext"] = {
        "get": {
            "responses": {
                "200": {
                    "description": "ext",
                    "content": {
                        "application/json": {
                            "schema": {
                                "$ref": "https://example.invalid/schemas/Secret.json"
                            }
                        }
                    },
                }
            }
        }
    }
    b_path = FIXTURES / case_id / "baseline.json"
    c_path = FIXTURES / case_id / "candidate.json"
    b_hash = _write(b_path, _dump(base))
    c_hash = _write(c_path, _dump(cand))
    cases.append(
        {
            "id": case_id,
            "bucket": "invalid_or_unsupported",
            "openapi_family": "openapi_3_1",
            "expected_classification": "unknown",
            "expected_change_status": "unknown",
            "expected_completeness": "complete",
            "expected_reason_code": "external_ref_unresolved",
            "multi_change": False,
            "gold_items": [],
            "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
            "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
            "mode": "compare",
            "safety": "external_ref",
            "never_non_breaking": True,
        }
    )

    # path-escape local $ref
    case_id = "path_escape_ref"
    base = _base_paths("3.0.3", n_ops=2)
    cand = _clone(base)
    cand["paths"]["/esc"] = {
        "get": {
            "responses": {
                "200": {
                    "description": "esc",
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "file:///etc/passwd"}
                        }
                    },
                }
            }
        }
    }
    b_path = FIXTURES / case_id / "baseline.json"
    c_path = FIXTURES / case_id / "candidate.json"
    b_hash = _write(b_path, _dump(base))
    c_hash = _write(c_path, _dump(cand))
    cases.append(
        {
            "id": case_id,
            "bucket": "invalid_or_unsupported",
            "openapi_family": "openapi_3_0",
            "expected_classification": "unknown",
            "expected_change_status": "unknown",
            "expected_completeness": "complete",
            "expected_reason_code": "comparison_failed",
            "multi_change": False,
            "gold_items": [],
            "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
            "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
            "mode": "compare",
            "safety": "path_escape",
            "never_non_breaking": True,
        }
    )

    # more invalid: empty doc, missing info, broken components ref, unsupported feature-ish
    extras = [
        ("empty_object", "{}", "openapi_3_0"),
        ("missing_paths", json.dumps({"openapi": "3.0.3", "info": {"title": "t", "version": "1"}}), "openapi_3_0"),
        (
            "broken_local_ref",
            _dump(
                {
                    "openapi": "3.1.0",
                    "info": {"title": "t", "version": "1"},
                    "paths": {
                        "/x": {
                            "get": {
                                "responses": {
                                    "200": {
                                        "description": "x",
                                        "content": {
                                            "application/json": {
                                                "schema": {
                                                    "$ref": "#/components/schemas/Missing"
                                                }
                                            }
                                        },
                                    }
                                }
                            }
                        }
                    },
                    "components": {"schemas": {}},
                }
            ),
            "openapi_3_1",
        ),
    ]
    for case_id, body, family in extras:
        base = _base_paths("3.0.3" if "3.0" in family else "3.1.0", n_ops=2)
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, body if body.endswith("\n") else body + "\n")
        cases.append(
            {
                "id": case_id,
                "bucket": "invalid_or_unsupported",
                "openapi_family": "invalid" if case_id in ("empty_object", "missing_paths") else family,
                "expected_classification": "unknown",
                "expected_change_status": "unknown",
                "expected_completeness": "complete",
                "expected_reason_code": "comparison_failed",
                "multi_change": False,
                "gold_items": [],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
                "never_non_breaking": True,
            }
        )

    # Valid 3.0.0 candidate with every path removed (plus an unknown x-
    # extension): a real breaking change, not a normalization refusal.
    case_id = "all_paths_removed_300"
    base = _base_paths("3.0.3", n_ops=2)
    cand = {
        "openapi": "3.0.0",
        "info": {"title": "t", "version": "1"},
        "paths": {},
        "x-kernector-unsupported": True,
    }
    b_path = FIXTURES / case_id / "baseline.json"
    c_path = FIXTURES / case_id / "candidate.json"
    b_hash = _write(b_path, _dump(base))
    c_hash = _write(c_path, _dump(cand))
    cases.append(
        {
            "id": case_id,
            "bucket": "breaking",
            "openapi_family": "openapi_3_0",
            "expected_classification": "breaking",
            "expected_change_status": "changed",
            "expected_completeness": "complete",
            "multi_change": True,
            "gold_items": [
                {
                    "change_id": f"{case_id}_rm_op_{i}",
                    "location": f"/paths/~1items~1{i}/get",
                    "classification": "breaking",
                }
                for i in range(2)
            ],
            "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
            "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
            "mode": "compare",
        }
    )

    # --- incomplete (3): harness stops the started engine mid-run ---
    # Large compact documents so the engine is still running when stopped.
    for idx in range(3):
        ver = "3.0.3" if idx < 2 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"incomplete_{idx:02d}"
        n_ops = 600
        base = _base_paths(ver, n_ops=n_ops)
        cand = _clone(base)
        for i in range(n_ops):
            cand["components"]["schemas"][f"Item{i}"]["properties"]["id"] = {
                "type": "integer"
            }
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base, compact=True))
        c_hash = _write(c_path, _dump(cand, compact=True))
        cases.append(
            {
                "id": case_id,
                "bucket": "incomplete",
                "openapi_family": oas_label,
                "expected_classification": "unknown",
                "expected_change_status": "unknown",
                "expected_completeness": "incomplete",
                "expected_reason_code": "incomplete_comparison",
                "multi_change": False,
                "gold_items": [],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare_truncated",
                "never_non_breaking": True,
            }
        )

    # --- warn_only_completed (5) ---
    # Baseline has an optional query parameter that the candidate removes:
    # oasdiff v1.44.0 reports `request-parameter-removed` at WARN (level 2)
    # and nothing at ERR, so the completed comparison is unconfirmed.
    for idx in range(5):
        ver = "3.0.3" if idx < 3 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"warn_only_{idx:02d}"
        cand = _base_paths(ver, n_ops=4)
        base = _clone(cand)
        base["paths"]["/items/0"]["get"]["parameters"] = [
            {
                "name": f"optional_{idx}",
                "in": "query",
                "required": False,
                "schema": {"type": "string"},
            }
        ]
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "warn_only_completed",
                "openapi_family": oas_label,
                "expected_classification": "unknown",
                "expected_change_status": "unknown",
                "expected_completeness": "complete",
                "expected_reason_code": "unconfirmed_change",
                "multi_change": False,
                "gold_items": [
                    {
                        "change_id": f"{case_id}_opt_param_removed",
                        "location": "/paths/~1items~10/get/parameters",
                        "classification": "unknown",
                    }
                ],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
            }
        )

    # --- local $ref schema changes (≥3) already partly in breaking; add explicit ---
    for idx in range(3):
        ver = "3.0.3" if idx == 0 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"local_ref_{idx:02d}"
        base = _base_paths(ver, n_ops=3)
        # extract schema to external file within fixture dir
        shared = {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
        }
        shared_path = FIXTURES / case_id / "shared_schema.json"
        shared_hash = _write(shared_path, _dump(shared))
        base["paths"]["/refed"] = {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "./shared_schema.json"}
                            }
                        },
                    }
                }
            }
        }
        cand = _clone(base)
        # Keep local $ref on both sides; mutate the referenced schema file (ERR).
        shared_cand = _clone(shared)
        shared_cand["properties"]["id"] = {"type": "integer"}
        shared_cand_path = FIXTURES / case_id / "shared_schema_candidate.json"
        cand["paths"]["/refed"]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"] = {"$ref": "./shared_schema_candidate.json"}
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        shared_cand_hash = _write(shared_cand_path, _dump(shared_cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "breaking",
                "openapi_family": oas_label,
                "expected_classification": "breaking",
                "expected_change_status": "changed",
                "expected_completeness": "complete",
                "multi_change": False,
                "local_ref": True,
                "gold_items": [
                    {
                        "change_id": f"{case_id}_schema",
                        "location": "/paths/~1refed/get/responses/200",
                        "classification": "breaking",
                    }
                ],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "referenced_files": [
                    _file_entry(shared_path, shared_hash),
                    _file_entry(shared_cand_path, shared_cand_hash),
                ],
                "mode": "compare",
            }
        )

    # Ensure OAS 3.0 / 3.1 minima with extra padding cases if needed
    def count_family(family: str) -> int:
        return sum(1 for c in cases if c.get("openapi_family") == family)

    pad = 0
    while count_family("openapi_3_0") < 20:
        case_id = f"pad_30_{pad:02d}"
        base = _base_paths("3.0.3", n_ops=3)
        cand = _clone(base)
        cand["info"]["title"] = f"Pad {pad}"
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "non_breaking",
                "openapi_family": "openapi_3_0",
                "expected_classification": "non_breaking",
                "expected_change_status": "changed",
                "expected_completeness": "complete",
                "multi_change": False,
                "gold_items": [
                    {
                        "change_id": f"{case_id}_title",
                        "location": "/info/title",
                        "classification": "non_breaking",
                    }
                ],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
            }
        )
        pad += 1

    pad = 0
    while count_family("openapi_3_1") < 20:
        case_id = f"pad_31_{pad:02d}"
        base = _base_paths("3.1.0", n_ops=3)
        cand = _clone(base)
        cand["info"]["title"] = f"Pad31 {pad}"
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "non_breaking",
                "openapi_family": "openapi_3_1",
                "expected_classification": "non_breaking",
                "expected_change_status": "changed",
                "expected_completeness": "complete",
                "multi_change": False,
                "gold_items": [
                    {
                        "change_id": f"{case_id}_title",
                        "location": "/info/title",
                        "classification": "non_breaking",
                    }
                ],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
            }
        )
        pad += 1

    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    assert len(cases) >= 50, len(cases)

    payload = {
        "protocol_version": 1,
        "issue": 735,
        "oasdiff_pin": {
            "image": (
                "tufin/oasdiff@sha256:"
                "7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456"
            ),
            "version": "v1.44.0",
            "licence": "Apache-2.0",
            "index_digest": (
                "sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456"
            ),
            "digest_status": "approved_digest_pinned",
        },
        "cases": cases,
    }
    CASES_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(cases)} cases -> {CASES_PATH}")
    print(
        "buckets:",
        {b: sum(1 for c in cases if c["bucket"] == b) for b in sorted({c["bucket"] for c in cases})},
    )
    print("openapi_3_0", count_family("openapi_3_0"), "openapi_3_1", count_family("openapi_3_1"))


if __name__ == "__main__":
    main()
