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


def _dump(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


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
    invalid_specs = [
        ("invalid_yaml", "not: [unterminated", "invalid_or_unsupported", "unknown"),
        (
            "unsupported_version",
            json.dumps({"openapi": "4.0.0", "info": {"title": "x", "version": "1"}, "paths": {}}),
            "invalid_or_unsupported",
            "unknown",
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
            "invalid_or_unsupported",
            "unknown",
        ),
        (
            "parse_error_json",
            "{openapi: not-json",
            "invalid_or_unsupported",
            "unknown",
        ),
    ]
    for name, body, bucket, _ in invalid_specs:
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
                "bucket": bucket,
                "openapi_family": "invalid",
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
        (
            "normalization_refusal",
            _dump(
                {
                    "openapi": "3.0.0",
                    "info": {"title": "t", "version": "1"},
                    "paths": {},
                    "x-kernector-unsupported": True,
                }
            ),
            "openapi_3_0",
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

    # --- incomplete (3): harness will truncate / kill ---
    for idx in range(3):
        ver = "3.0.3" if idx < 2 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"incomplete_{idx:02d}"
        base = _base_paths(ver, n_ops=20)
        cand = _clone(base)
        # large delta so run takes measurable time
        for i in range(20):
            cand["paths"].pop(f"/items/{i}", None)
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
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
    # Prefer changes that oasdiff often reports as WARN (e.g. adding optional
    # request parameter, response property relaxation). Labels allow unconfirmed.
    for idx in range(5):
        ver = "3.0.3" if idx < 3 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"warn_only_{idx:02d}"
        base = _base_paths(ver, n_ops=4)
        cand = _clone(base)
        # Add optional query parameter — often warn-level / non-breaking depending on pin
        cand["paths"]["/items/0"]["get"]["parameters"] = [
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
                "alternate_acceptable": [
                    {
                        "classification": "non_breaking",
                        "change_status": "changed",
                        "completeness": "complete",
                    }
                ],
                "multi_change": False,
                "gold_items": [
                    {
                        "change_id": f"{case_id}_opt_param",
                        "location": "/paths/~1items~10/get/parameters",
                        "classification": "non_breaking",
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
        _ = shared_hash
        _ = _write(shared_cand_path, _dump(shared_cand))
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
            "image": "tufin/oasdiff:v1.44.0",
            "version": "v1.44.0",
            "licence": "Apache-2.0",
            "index_digest": None,
            "digest_status": "unverified_at_generation",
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
