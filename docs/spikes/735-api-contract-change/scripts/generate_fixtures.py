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


def _base_paths(
    version: str,
    n_ops: int = 8,
    *,
    title: str = "Sample API",
    info_version: str = "1.0.0",
) -> dict:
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
        "info": {"title": title, "version": info_version},
        "paths": paths,
        "components": {"schemas": schemas},
    }
    return doc


def _apply_breaking_mutation(cand: dict, idx: int) -> tuple[list[dict], list[str]]:
    """Diversify ERR kinds so recall is not path-removal-only.

    idx 0–4 keep multi path-removals; idx ≥5 cycle through distinct ERR types.
    """
    gold_items: list[dict] = []
    tags: list[str] = []
    case_id = f"breaking_{idx:02d}"
    path_keys = list(cand["paths"])
    target = f"/items/{idx % len(path_keys)}" if path_keys else "/items/0"
    kind = "path_removed" if idx < 5 else (
        "required_prop",
        "response_removed",
        "type_changed",
        "request_required",
        "status_removed",
    )[(idx - 5) % 5]

    if kind == "path_removed" or idx < 5:
        removed = cand["paths"].pop(f"/items/{idx % 8}", None)
        assert removed is not None
        gold_items.append(
            {
                "change_id": f"{case_id}_rm_op",
                "location": f"/paths/~1items~1{idx % 8}/get",
                "classification": "breaking",
            }
        )
        tags.append("path-removed")
        if idx < 5:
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
        return gold_items, tags

    schema_name = f"Item{idx % 8}"
    # Gold locations use /paths/.../get so gold_location() matches oasdiff
    # item_location() ("GET /items/N"). Schema pointers never match.
    op_gold = f"/paths/~1items~1{idx % 8}/get"
    if kind == "required_prop":
        # Removing a required response property is ERR (adding one is INFO only).
        schema = cand["components"]["schemas"][schema_name]
        del schema["properties"]["id"]
        schema["required"] = [r for r in schema.get("required", []) if r != "id"]
        gold_items.append(
            {
                "change_id": f"{case_id}_rm_req_prop",
                "location": op_gold,
                "classification": "breaking",
            }
        )
        tags.append("required-property-removed")
    elif kind == "response_removed":
        op = cand["paths"][target]["get"]
        del op["responses"]["200"]
        op["responses"]["204"] = {"description": "no content"}
        gold_items.append(
            {
                "change_id": f"{case_id}_rm_resp",
                "location": op_gold,
                "classification": "breaking",
            }
        )
        tags.append("response-removed")
    elif kind == "type_changed":
        cand["components"]["schemas"][schema_name]["properties"]["id"] = {
            "type": "integer"
        }
        gold_items.append(
            {
                "change_id": f"{case_id}_type",
                "location": op_gold,
                "classification": "breaking",
            }
        )
        tags.append("type-changed")
    elif kind == "request_required":
        cand["paths"][target]["get"]["requestBody"] = {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["payload"],
                        "properties": {"payload": {"type": "string"}},
                    }
                }
            },
        }
        gold_items.append(
            {
                "change_id": f"{case_id}_req_body",
                "location": op_gold,
                "classification": "breaking",
            }
        )
        tags.append("request-body-required")
    else:  # status_removed — drop 200, leave only an error response
        op = cand["paths"][target]["get"]
        del op["responses"]["200"]
        op["responses"]["500"] = {"description": "error"}
        gold_items.append(
            {
                "change_id": f"{case_id}_rm_200",
                "location": op_gold,
                "classification": "breaking",
            }
        )
        tags.append("success-response-removed")
    return gold_items, tags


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

    # --- breaking (15): ≥5 multi-change; diversify ERR kinds for idx≥5 ---
    for idx in range(15):
        ver = "3.0.3" if idx < 8 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"breaking_{idx:02d}"
        base = _base_paths(ver, title=f"Breaking API {idx}")
        cand = _clone(base)
        gold_items, _tags = _apply_breaking_mutation(cand, idx)
        multi = idx < 5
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

    # --- unchanged (5): identical pairs, content-distinct across cases ---
    for idx in range(5):
        ver = "3.0.3" if idx < 3 else "3.1.0"
        oas_label = "openapi_3_0" if ver.startswith("3.0") else "openapi_3_1"
        case_id = f"unchanged_{idx:02d}"
        base = _base_paths(
            ver,
            n_ops=4 + idx,
            title=f"Unchanged API {idx}",
            info_version=f"1.{idx}.0",
        )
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
        n_ops = 600 + idx
        base = _base_paths(
            ver,
            n_ops=n_ops,
            title=f"Incomplete API {idx}",
            info_version=f"0.{idx}.0",
        )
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
        base = _base_paths(ver, n_ops=3, title=f"Ref API {idx}")
        # extract schema to external file within fixture dir
        shared = {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "name": {"type": "string"},
                f"marker_{idx}": {"type": "string"},
            },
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

    # Nested `#/` inside a companion must fail closed (not silently drop).
    # Main docs define Inner so a naive bundler would re-base the companion
    # fragment onto the main schema and miss the candidate type change.
    nested_id = "nested_fragment_ref"
    nested_dir = FIXTURES / nested_id
    nested_companion_base = {
        "components": {
            "schemas": {
                "Outer": {
                    "type": "object",
                    "properties": {
                        "inner": {"$ref": "#/components/schemas/Inner"},
                    },
                },
                "Inner": {"type": "string"},
            }
        }
    }
    nested_companion_cand = {
        "components": {
            "schemas": {
                "Outer": {
                    "type": "object",
                    "properties": {
                        "inner": {"$ref": "#/components/schemas/Inner"},
                    },
                },
                "Inner": {"type": "integer"},
            }
        }
    }
    nested_main = {
        "openapi": "3.0.3",
        "info": {"title": "Nested Fragment Ref", "version": "1.0.0"},
        "paths": {
            "/nested": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "./schemas.json#/components/schemas/Outer"
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "Inner": {"type": "string"},
            }
        },
    }
    nested_main_cand = _clone(nested_main)
    nested_main_cand["paths"]["/nested"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"] = {"$ref": "./schemas_candidate.json#/components/schemas/Outer"}
    nested_schema_path = nested_dir / "schemas.json"
    nested_schema_cand_path = nested_dir / "schemas_candidate.json"
    nested_b_path = nested_dir / "baseline.json"
    nested_c_path = nested_dir / "candidate.json"
    nested_schema_hash = _write(nested_schema_path, _dump(nested_companion_base))
    nested_schema_cand_hash = _write(
        nested_schema_cand_path, _dump(nested_companion_cand)
    )
    nested_b_hash = _write(nested_b_path, _dump(nested_main))
    nested_c_hash = _write(nested_c_path, _dump(nested_main_cand))
    cases.append(
        {
            "id": nested_id,
            "bucket": "known_engine_limit",
            "openapi_family": "openapi_3_0",
            "expected_classification": "unknown",
            "expected_change_status": "unknown",
            "expected_completeness": "complete",
            "expected_reason_code": "comparison_failed",
            "multi_change": False,
            "gold_items": [],
            "baseline": {
                "path": str(nested_b_path.relative_to(SPIKE_ROOT)),
                "sha256": nested_b_hash,
            },
            "candidate": {
                "path": str(nested_c_path.relative_to(SPIKE_ROOT)),
                "sha256": nested_c_hash,
            },
            "referenced_files": [
                _file_entry(nested_schema_path, nested_schema_hash),
                _file_entry(nested_schema_cand_path, nested_schema_cand_hash),
            ],
            "mode": "compare",
            "never_non_breaking": True,
            "notes": (
                "Main defines Inner; companion nested #/ must not be inlined "
                "(naive rebase would miss Inner type change → silent non_breaking)"
            ),
        }
    )

    def _known_limit_base(case_id: str) -> dict:
        base = _base_paths("3.0.3", n_ops=2, title=f"Known limit {case_id}")
        base["paths"]["/items/0"]["get"]["parameters"] = [
            {
                "name": "ids",
                "in": "query",
                "schema": {"type": "array", "items": {"type": "string"}},
                "style": "form",
                "explode": True,
            }
        ]
        base["servers"] = [{"url": "/v1"}]
        base["paths"]["/items/0"]["post"] = {
            "requestBody": {
                "required": True,
                "content": {
                    "application/x-www-form-urlencoded": {
                        "schema": {
                            "type": "object",
                            "properties": {
                                "tags": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                }
                            },
                        },
                        "encoding": {"tags": {"style": "form", "explode": True}},
                    }
                },
            },
            "responses": {"200": {"description": "ok"}},
        }
        return base

    def _append_known_limit(case_id: str, mutate) -> None:
        base = _known_limit_base(case_id)
        cand = _clone(base)
        mutate(cand)
        b_path = FIXTURES / case_id / "baseline.json"
        c_path = FIXTURES / case_id / "candidate.json"
        b_hash = _write(b_path, _dump(base))
        c_hash = _write(c_path, _dump(cand))
        cases.append(
            {
                "id": case_id,
                "bucket": "known_engine_limit",
                "openapi_family": "openapi_3_0",
                "expected_classification": "unknown",
                "expected_change_status": "unknown",
                "expected_completeness": "complete",
                "expected_reason_code": "unconfirmed_change",
                "multi_change": False,
                "gold_items": [],
                "baseline": {"path": str(b_path.relative_to(SPIKE_ROOT)), "sha256": b_hash},
                "candidate": {"path": str(c_path.relative_to(SPIKE_ROOT)), "sha256": c_hash},
                "mode": "compare",
                "never_non_breaking": True,
                "notes": (
                    "Known oasdiff gap: structural delta may emit empty [] while "
                    "fingerprints differ → unconfirmed_change (never non_breaking)"
                ),
            }
        )

    _append_known_limit(
        "known_limit_explode_query",
        lambda c: c["paths"]["/items/0"]["get"]["parameters"].__setitem__(
            0, {**c["paths"]["/items/0"]["get"]["parameters"][0], "explode": False}
        ),
    )
    _append_known_limit(
        "known_limit_style_query",
        lambda c: c["paths"]["/items/0"]["get"]["parameters"].__setitem__(
            0,
            {
                **c["paths"]["/items/0"]["get"]["parameters"][0],
                "style": "pipeDelimited",
            },
        ),
    )
    _append_known_limit(
        "known_limit_encoding_explode",
        lambda c: c["paths"]["/items/0"]["post"]["requestBody"]["content"][
            "application/x-www-form-urlencoded"
        ]["encoding"].__setitem__("tags", {"style": "form", "explode": False}),
    )
    _append_known_limit(
        "known_limit_servers",
        lambda c: c.__setitem__("servers", [{"url": "/v2"}]),
    )

    # Missed opaque delta + harmless INFO must still be unconfirmed.
    info_opaque_id = "known_limit_info_plus_opaque"
    info_opaque_base = _known_limit_base(info_opaque_id)
    info_opaque_cand = _clone(info_opaque_base)
    info_opaque_cand["servers"] = [{"url": "/v2"}]
    info_opaque_cand["components"]["schemas"]["Item0"]["properties"]["nickname"] = {
        "type": "string",
        "description": "optional INFO-only addition",
    }
    info_opaque_b_path = FIXTURES / info_opaque_id / "baseline.json"
    info_opaque_c_path = FIXTURES / info_opaque_id / "candidate.json"
    info_opaque_b_hash = _write(info_opaque_b_path, _dump(info_opaque_base))
    info_opaque_c_hash = _write(info_opaque_c_path, _dump(info_opaque_cand))
    cases.append(
        {
            "id": info_opaque_id,
            "bucket": "known_engine_limit",
            "openapi_family": "openapi_3_0",
            "expected_classification": "unknown",
            "expected_change_status": "unknown",
            "expected_completeness": "complete",
            "expected_reason_code": "unconfirmed_change",
            "multi_change": False,
            "gold_items": [],
            "baseline": {
                "path": str(info_opaque_b_path.relative_to(SPIKE_ROOT)),
                "sha256": info_opaque_b_hash,
            },
            "candidate": {
                "path": str(info_opaque_c_path.relative_to(SPIKE_ROOT)),
                "sha256": info_opaque_c_hash,
            },
            "mode": "compare",
            "never_non_breaking": True,
            "notes": (
                "servers change (oasdiff-blind) plus optional property INFO must "
                "still map to unconfirmed_change, never non_breaking"
            ),
        }
    )

    # Title-only change: can yield empty [] with fingerprint mismatch.
    title_id = "title_only_empty_diff"
    title_base = _base_paths("3.1.0", n_ops=3, title="Title Base")
    title_cand = _clone(title_base)
    title_cand["info"]["title"] = "Title Changed Only"
    title_b_path = FIXTURES / title_id / "baseline.json"
    title_c_path = FIXTURES / title_id / "candidate.json"
    title_b_hash = _write(title_b_path, _dump(title_base))
    title_c_hash = _write(title_c_path, _dump(title_cand))
    cases.append(
        {
            "id": title_id,
            "bucket": "known_engine_limit",
            "openapi_family": "openapi_3_1",
            "expected_classification": "unknown",
            "expected_change_status": "unknown",
            "expected_completeness": "complete",
            "expected_reason_code": "unconfirmed_change",
            "multi_change": False,
            "gold_items": [],
            "baseline": {
                "path": str(title_b_path.relative_to(SPIKE_ROOT)),
                "sha256": title_b_hash,
            },
            "candidate": {
                "path": str(title_c_path.relative_to(SPIKE_ROOT)),
                "sha256": title_c_hash,
            },
            "mode": "compare",
            "never_non_breaking": True,
            "notes": (
                "Info.title-only delta: empty engine [] with distinct fingerprints "
                "must be unconfirmed_change (never non_breaking)"
            ),
        }
    )

    # Ensure OAS 3.0 / 3.1 minima with real optional-prop INFO padding.
    def count_family(family: str) -> int:
        return sum(1 for c in cases if c.get("openapi_family") == family)

    pad = 0
    while count_family("openapi_3_0") < 20:
        case_id = f"pad_30_{pad:02d}"
        base = _base_paths("3.0.3", n_ops=3 + (pad % 2), title=f"Pad Base {pad}")
        cand = _clone(base)
        cand["components"]["schemas"]["Item0"]["properties"][f"extra_{pad}"] = {
            "type": "string",
            "description": f"optional pad field {pad}",
        }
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
                        "change_id": f"{case_id}_opt_prop",
                        "location": "/components/schemas/Item0",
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
        base = _base_paths("3.1.0", n_ops=3 + (pad % 2), title=f"Pad31 Base {pad}")
        cand = _clone(base)
        cand["components"]["schemas"]["Item0"]["properties"][f"extra31_{pad}"] = {
            "type": "string",
            "description": f"optional pad31 field {pad}",
        }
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
                        "change_id": f"{case_id}_opt_prop",
                        "location": "/components/schemas/Item0",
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
