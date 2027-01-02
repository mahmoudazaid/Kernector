#!/usr/bin/env python3
"""Record public OpenAPI normalization and product ingest/compare outcomes.

Does not print specification bodies. Product fail-closed rejections are
compared with an independent ``openapi_spec_validator`` check.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import yaml
from openapi_spec_validator import validate
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from domain.contract_change.models import (  # noqa: E402
    ContractDocumentInput,
    ContractDocumentProvenance,
    NormalizationFailure,
    fingerprint_contract_document,
)
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer  # noqa: E402
from poc.config_d.runtime import build_product_callables, require_oasdiff_runtime  # noqa: E402

DATASET = REPO / "data" / "eval" / "datasets" / "openapi" / "v1"
GROUND_TRUTH = REPO / "data" / "eval" / "benchmarks" / "api_contract" / "v1" / "ground_truth.json"
DEFAULT_OUT = SPIKE_EVAL / ".run" / "phase3" / "t50u" / "openapi_public_diagnosis.json"


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _first_line(text: str) -> str:
    return (text or "").splitlines()[0][:240] if text else ""


def _independent_validate(document: Any) -> tuple[bool, str]:
    try:
        validate(document)
    except OpenAPISpecValidatorError as exc:
        return False, _first_line(str(exc))
    except Exception as exc:  # noqa: BLE001 — independent validator may raise other errors
        return False, _first_line(f"{type(exc).__name__}: {exc}")
    return True, ""


def _load_yaml(path: Path) -> tuple[bytes, Any, str]:
    raw = path.read_bytes()
    parsed = yaml.safe_load(raw.decode("utf-8"))
    version = ""
    if isinstance(parsed, dict):
        version = str(parsed.get("openapi") or parsed.get("swagger") or "")
    return raw, parsed, version


def diagnose_specs() -> list[dict[str, Any]]:
    normalizer = OfflineSpecificationNormalizer()
    rows: list[dict[str, Any]] = []
    for path in sorted((DATASET / "specs").glob("*.yaml")):
        raw, parsed, version = _load_yaml(path)
        independent_ok, independent_error = (
            _independent_validate(parsed) if isinstance(parsed, dict) else (False, "root is not an object")
        )
        result = normalizer.normalize(
            ContractDocumentInput(
                raw_bytes=raw,
                media_hint="yaml",
                declared_format="unknown",
                content_fingerprint=fingerprint_contract_document(raw, ()),
                provenance=ContractDocumentProvenance(
                    source_kind="synthetic_fixture",
                    locator=path.name,
                ),
                referenced_documents=(),
            )
        )
        product_ok = not isinstance(result, NormalizationFailure)
        failure_code = None if product_ok else str(result.code.value)
        message = None if product_ok else _first_line(result.message)
        rejection_class = "accepted"
        if not product_ok and not independent_ok:
            rejection_class = "correct_fail_closed_independently_invalid"
        elif not product_ok and independent_ok:
            rejection_class = "kernector_defect_candidate"
        elif product_ok and not independent_ok:
            rejection_class = "kernector_accepted_independently_invalid"
        rows.append(
            {
                "spec": path.name,
                "sha256": _sha256(raw),
                "openapi_or_swagger": version,
                "independent_valid": independent_ok,
                "independent_error": independent_error,
                "product_ok": product_ok,
                "failure_code": failure_code,
                "product_error": message,
                "rejection_class": rejection_class,
            }
        )
    return rows


def diagnose_pairs(spec_rows: list[dict[str, Any]]) -> dict[str, Any]:
    require_oasdiff_runtime()
    ingest_fn, compare_fn = build_product_callables(project_id="eval-proj")
    manifest = json.loads((DATASET / "manifest.json").read_text(encoding="utf-8"))
    expected = {
        item["pair_id"]: item
        for item in json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))[
            "pairs"
        ]
    }
    by_name = {row["spec"]: row for row in spec_rows}
    pairs: list[dict[str, Any]] = []
    ingest_ok = 0
    for pair in manifest["pairs"]:
        baseline_name = Path(pair["baseline_spec"]).name
        candidate_name = Path(pair["candidate_spec"]).name
        baseline_row = by_name[baseline_name]
        candidate_row = by_name[candidate_name]
        record: dict[str, Any] = {
            "pair_id": pair["pair_id"],
            "expected_breaking": expected[pair["pair_id"]].get("expected_breaking"),
            "baseline_product_ok": baseline_row["product_ok"],
            "candidate_product_ok": candidate_row["product_ok"],
            "ingest_ok": False,
            "compare": None,
        }
        if not (baseline_row["product_ok"] and candidate_row["product_ok"]):
            record["blocked_reason"] = "fail_closed_normalization"
            pairs.append(record)
            continue
        baseline_bytes = (DATASET / pair["baseline_spec"]).read_bytes()
        candidate_bytes = (DATASET / pair["candidate_spec"]).read_bytes()
        try:
            baseline_rev = ingest_fn(
                document_bytes=baseline_bytes,
                contract_id=pair["pair_id"],
                source_id=f"{pair['pair_id']}-baseline",
            )
            candidate_rev = ingest_fn(
                document_bytes=candidate_bytes,
                contract_id=pair["pair_id"],
                source_id=f"{pair['pair_id']}-candidate",
            )
            compared = compare_fn(
                contract_id=pair["pair_id"],
                baseline_revision_id=baseline_rev["revision_id"],
                candidate_revision_id=candidate_rev["revision_id"],
            )
        except Exception as exc:  # noqa: BLE001 — record product-path failures
            record["error"] = f"{type(exc).__name__}: {_first_line(str(exc))}"
            pairs.append(record)
            continue
        record["ingest_ok"] = True
        ingest_ok += 1
        record["compare"] = compared
        predicted_breaking = None
        availability = str(compared.get("availability") or "")
        if compared.get("finding_count") == 0 and availability:
            predicted_breaking = False
        record["predicted_breaking_unconfirmed"] = predicted_breaking
        pairs.append(record)
    return {
        "pair_count": len(pairs),
        "product_ingest_success": ingest_ok,
        "pairs": pairs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose public OpenAPI normalization")
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    parser.add_argument("--skip-product-compare", action="store_true")
    args = parser.parse_args()
    specs = diagnose_specs()
    payload: dict[str, Any] = {
        "dataset_id": "openapi_public_change_eval",
        "dataset_version": "v1",
        "acceptance_grade": False,
        "successful_product_normalizations": sum(1 for row in specs if row["product_ok"]),
        "failed_product_normalizations": sum(1 for row in specs if not row["product_ok"]),
        "kernector_defect_candidates": [
            row["spec"] for row in specs if row["rejection_class"] == "kernector_defect_candidate"
        ],
        "specs": specs,
    }
    if not args.skip_product_compare:
        payload["product_pairs"] = diagnose_pairs(specs)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "successful_product_normalizations": payload["successful_product_normalizations"],
                "failed_product_normalizations": payload["failed_product_normalizations"],
                "kernector_defect_candidates": payload["kernector_defect_candidates"],
                "product_ingest_success": (payload.get("product_pairs") or {}).get(
                    "product_ingest_success"
                ),
                "output": str(out),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
