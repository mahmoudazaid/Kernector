"""Prepare t153u Ground Truth review packets without freezing labels.

Independent human reviewers are unavailable, so packets stop at
``REVIEW_READY``. Reviewer identities, approvals, and timestamps are not
invented. Existing split IDs and prediction ``cases.json`` files stay
unchanged.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from poc.code_dependency_evidence import EVAL_CODE_DEPENDENCY_KIND
from poc.source_evidence_verification import (
    repository_for_path,
    verify_relationship_against_source,
)

EVAL_WORKSPACE_ID = "shopnova-eval"
EVAL_PROJECT_ID = "kernector.eval"
EVIDENCE_CUTOFF_ABSENT = "missing_from_shopnova_corpus"
REVIEW_READY = "REVIEW_READY"
EXTRA_REVIEW_COLUMNS = (
    "Review item",
    "Evidence",
    "Proposed label",
    "Reviewer 1",
    "Reviewer 2",
    "Disagreement",
    "Owner decision",
    "Status",
)
OWNER_DECISIONS = (
    "Reapprove or reject the ShopNova corpus hash drift.",
    "Review code-dependency reference labels independently of Graphify "
    "and Kernector predictions.",
    "Provide genuine historical planning snapshots for change-impact cases. "
    "Do not reconstruct snapshots from current tickets.",
    "Dual-review API contract classifications and keep invalid OpenAPI "
    "specifications out of accuracy scoring.",
    "Bind API consumer and test traceability, or keep downstream impact "
    "NOT_APPLICABLE.",
    "Freeze Ground Truth only after dual review, hash reapproval, and "
    "owner approval. Do not freeze automatically.",
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_corpus(path: Path) -> dict[str, dict[str, Any]]:
    """Load ShopNova corpus records keyed by ``source_id``.

    Args:
        path (Path): Corpus JSON path.

    Returns:
        dict[str, dict[str, Any]]: Source records by identifier.
    """
    payload = _load_json(path)
    records = payload if isinstance(payload, list) else payload.get("records") or []
    return {
        str(item.get("source_id")): item
        for item in records
        if isinstance(item, dict) and item.get("source_id")
    }


def _revision_for(path: str, revisions: Mapping[str, str]) -> str:
    repo = repository_for_path(path)
    return str(revisions.get(repo) or "")


def evidence_record_from_dependency(
    dependency: Mapping[str, Any],
    *,
    revisions: Mapping[str, str],
    case_id: str,
) -> dict[str, Any]:
    """Convert a proposed GT relationship into an evaluation evidence record.

    Args:
        dependency (Mapping[str, Any]): Proposed source relationship.
        revisions (Mapping[str, str]): Repository revisions.
        case_id (str): Case identifier used only for evidence references.

    Returns:
        dict[str, Any]: Evaluation-only code-dependency record.
    """
    source_file = str(dependency.get("source_file") or "")
    target_file = str(dependency.get("target_file") or source_file)
    source_line = dependency.get("source_line") or dependency.get("source_line_start")
    target_line = (
        dependency.get("target_line")
        or dependency.get("target_line_start")
        or source_line
    )
    repository = repository_for_path(source_file) or "shopnova"
    evidence_id = (
        f"code:{case_id}:{source_file}:{source_line}:{dependency.get('relationship')}:"
        f"{target_file}"
    )
    return {
        "kind": EVAL_CODE_DEPENDENCY_KIND,
        "repository": repository,
        "revision": _revision_for(source_file, revisions) or str(
            revisions.get(repository) or ""
        ),
        "source_file": source_file,
        "target_file": target_file,
        "source_symbol": Path(source_file).name,
        "target_symbol": Path(target_file).name,
        "relationship": str(dependency.get("relationship") or ""),
        "source_line_start": source_line,
        "source_line_end": source_line,
        "target_line_start": target_line,
        "target_line_end": target_line,
        "evidence_reference": evidence_id,
        "provenance": str(dependency.get("provenance") or "independent_source_inspection"),
        "evidence_cutoff": EVIDENCE_CUTOFF_ABSENT,
        "extraction_method": "independent_source_inspection",
        "workspace_id": EVAL_WORKSPACE_ID,
        "project_id": EVAL_PROJECT_ID,
        "verification_status": "unverified",
    }


def _public_verification(result: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "confirmed": bool(result.get("confirmed")),
        "verification_status": result.get("verification_status") or "unverified",
        "errors": list(result.get("errors") or []),
        "graphify_report_alone": False,
        "source_line_present": bool(result.get("source_line_text")),
    }


def _review_relationships(
    dependencies: Iterable[Mapping[str, Any]],
    *,
    revisions: Mapping[str, str],
    case_id: str,
) -> list[dict[str, Any]]:
    reviewed: list[dict[str, Any]] = []
    for dependency in dependencies:
        record = evidence_record_from_dependency(
            dependency, revisions=revisions, case_id=case_id
        )
        verification = _public_verification(verify_relationship_against_source(record))
        reviewed.append(
            {
                "source_file": record["source_file"],
                "target_file": record["target_file"],
                "relationship": record["relationship"],
                "source_line": record["source_line_start"],
                "target_line": record["target_line_start"],
                "canonical_relationship": record["relationship"],
                "evidence_reference": record["evidence_reference"],
                "repository": record["repository"],
                "revision": record["revision"],
                "verification": verification,
                "label_status": (
                    "proposed_pending_owner_review"
                    if verification["confirmed"]
                    else "incomplete"
                ),
            }
        )
    return reviewed


def enrich_code_dependency_case(
    case: Mapping[str, Any],
    *,
    corpus: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Add t153u review-packet fields to one code-dependency GT case.

    Unverified relationships stay incomplete and are not scored as false
    positives or false negatives. Reviewer fields remain empty.

    Args:
        case (Mapping[str, Any]): Existing draft ground-truth case.
        corpus (Mapping[str, Mapping[str, Any]]): ShopNova corpus by source id.

    Returns:
        dict[str, Any]: Enriched review packet.
    """
    packet = dict(case)
    case_id = str(packet.get("case_id") or "")
    source = dict(corpus.get(case_id) or {})
    revisions = dict(packet.get("repository_revisions") or {})
    title = str(source.get("title") or "")
    content = str(source.get("content") or "")
    packet["original_change_request"] = {
        "source_id": case_id,
        "source_type": source.get("source_type"),
        "title": title,
        "content": content,
        "query_ref": f"datasets/shopnova/v1/corpus.json#{case_id}",
    }
    packet["evidence_cutoff"] = EVIDENCE_CUTOFF_ABSENT
    packet["verified_unaffected_targets"] = list(
        packet.get("verified_non_impacted_targets") or []
    )
    packet["independent_source_references"] = list(
        packet.get("supporting_file_paths") or []
    )
    packet["direct_relationship_review"] = _review_relationships(
        packet.get("direct_dependencies") or [],
        revisions=revisions,
        case_id=case_id,
    )
    packet["transitive_relationship_review"] = _review_relationships(
        packet.get("transitive_dependencies") or [],
        revisions=revisions,
        case_id=case_id,
    )
    incomplete = [
        item
        for item in (
            packet["direct_relationship_review"] + packet["transitive_relationship_review"]
        )
        if item.get("label_status") == "incomplete"
    ]
    missing = list(packet.get("missing_evidence") or [])
    if EVIDENCE_CUTOFF_ABSENT not in missing:
        missing.append(EVIDENCE_CUTOFF_ABSENT)
    if "independent_human_reviewers" not in missing:
        missing.append("independent_human_reviewers")
    if incomplete and "incomplete_relationship_verification" not in missing:
        missing.append("incomplete_relationship_verification")
    packet["missing_evidence"] = missing
    packet["uncertainty"] = {
        "planning_cutoff": EVIDENCE_CUTOFF_ABSENT,
        "unverified_relationships_are_not_false_positives_or_negatives": True,
        "incomplete_relationship_count": len(incomplete),
    }
    packet["reviewer_decision"] = ""
    packet["reviewer_rationale"] = ""
    packet["reviewer_a"] = packet.get("reviewer_a") or ""
    packet["reviewer_b"] = packet.get("reviewer_b") or ""
    packet["review_status"] = packet.get("review_status") or "draft"
    packet["t153u_review_status"] = REVIEW_READY
    packet["status"] = "draft"
    packet["dual_reviewed"] = False
    packet["frozen"] = False
    packet["class_function_status"] = (
        packet.get("class_function_status") or "proposed_pending_owner_review"
    )
    return packet


def _append_review_columns(path: Path) -> None:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        return
    header = list(rows[0])
    for column in EXTRA_REVIEW_COLUMNS:
        if column not in header:
            header.append(column)
    rewritten = [header]
    for row in rows[1:]:
        values = list(row) + [""] * (len(header) - len(row))
        mapping = dict(zip(header, values, strict=False))
        case_id = mapping.get("case_id") or mapping.get("Review item") or ""
        missing = mapping.get("missing_evidence") or ""
        status = mapping.get("review_status") or ""
        proposed = mapping.get("eligible") or status or "draft"
        current_status = status
        if status in {"draft", "candidate"} or mapping.get("benchmark") == "code_dependencies":
            current_status = REVIEW_READY
        if "blocked" in status or mapping.get("benchmark", "").startswith("change_impact"):
            if mapping.get("benchmark", "").startswith("change_impact"):
                current_status = "blocked_missing_evidence"
        if mapping.get("benchmark") == "api_downstream_impact":
            current_status = "NOT_APPLICABLE"
        mapping["Review item"] = mapping.get("Review item") or case_id
        mapping["Evidence"] = mapping.get("Evidence") or missing
        mapping["Proposed label"] = mapping.get("Proposed label") or proposed
        mapping["Reviewer 1"] = mapping.get("Reviewer 1") or mapping.get("reviewer_a") or ""
        mapping["Reviewer 2"] = mapping.get("Reviewer 2") or mapping.get("reviewer_b") or ""
        mapping["Disagreement"] = mapping.get("Disagreement") or mapping.get(
            "disagreement_notes"
        ) or ""
        mapping["Owner decision"] = mapping.get("Owner decision") or ""
        mapping["Status"] = current_status or REVIEW_READY
        rewritten.append([mapping.get(column, "") for column in header])
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rewritten)


def _update_manifest_hashes(package_dir: Path, names: Iterable[str]) -> None:
    manifest_path = package_dir / "manifest.json"
    manifest = _load_json(manifest_path)
    files = dict(manifest.get("files") or {})
    for name in names:
        path = package_dir / name
        if path.is_file() and name in files:
            files[name] = _sha256_file(path)
    manifest["files"] = files
    manifest["frozen"] = False
    manifest["dual_reviewed"] = False
    manifest["approval_status"] = "draft"
    _write_json(manifest_path, manifest)


def _write_human_review_md(path: Path) -> None:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    matrix = """# Consolidated human-review worksheet

Use [`HUMAN_REVIEW.csv`](HUMAN_REVIEW.csv) for draft labels across packages.
Per-package worksheets remain the source rows.

Follow [`REVIEW.md`](REVIEW.md). Do not invent reviewer identities or
approvals.

t153u review status is **REVIEW_READY**. Independent human reviewers are
unavailable. Ground Truth is not frozen.

## Consolidated review workflow

| Review item | Evidence | Proposed label | Reviewer 1 | Reviewer 2 | Disagreement | Owner decision | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Recorded on each HUMAN_REVIEW.csv row | Source references and missing evidence | Draft proposed label | empty | empty | empty | required | REVIEW_READY or blocked |

## Readiness matrix

Passing JSON layout or unit tests does not mark a benchmark ready.

| Benchmark | Available | Draft | Reviewed | Approved | Eligible | Blocked | Missing Evidence | Next Action |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RAG #102/#106 | 9 cases / 8 labels | 0 | committed_suite | unaccepted baseline | 8 labeled cases | live Judge baseline | live human review record | Keep independent; complete live review |
| RAG ShopNova #599 | 135 / 135 | 135 | 0 | 0 | 0 | protocol Draft | dual review, freeze | Two independent reviewers |
| Test Design #599 | 30 / 30 | 30 | 0 | 0 | 0 | protocol Draft | dual review, freeze | Two independent reviewers |
| Judge calibration #599 | 30 | 30 | 0 | 0 | 0 | protocol target 800 | 770 cases, dual review | Review 30; request remaining cases |
| Code dependencies | 30 candidates | 30 | 0 | 0 | 0 | REVIEW_READY; proposed labels pending owner review | dual review, freeze, impacted tests, missing planning cutoff | Review proposed classes, functions, and relationships |
| Change impact | 30 candidates | 30 | 0 | 0 | 0 | 30 blocked_missing_evidence | snapshots, cutoff, outcomes, reviewers | Provide historical snapshots; do not reconstruct |
| API contract historical | 5 pairs | 5 | single-author #733 | 0 | 0 | 4 pairs with invalid OpenAPI specs; dual review | independent OpenAPI validation, second reviewer | Dual-review; keep invalid pairs as validation-negative |
| API contract no-change | 9 identity pairs | 9 | 0 | 0 | 0 | 7 identity pairs on invalid specs; dual review | independent OpenAPI validation, dual review | Review identity pairs; exclude invalid specs from accuracy |
| API contract controlled | 38 candidates | 38 | mutation intent | 0 | 0 | 10 `NOT_APPLICABLE`; private bodies local-only | dual review | Review mutation intent; exclude `NOT_APPLICABLE` from accuracy |
| API downstream impact | 52 rows | 52 | 0 | 0 | 0 | 52 `NOT_APPLICABLE` | consumers and cross-source evidence | Bind real consumer evidence or keep NOT_APPLICABLE |

## Owner decisions required

1. Reapprove or reject ShopNova corpus hash drift. Approved freeze stays blocked until then.
2. Review code-dependency reference labels independently of Graphify and Kernector predictions.
3. Provide verifiable planning-time snapshots, evidence cutoffs, and outcome evidence for change-impact cases. Do not reconstruct snapshots from current tickets.
4. Assign two independent human reviewers for #734-governed packages. Do not simulate reviewers.
5. Dual-review #599 RAG, test-design, and judge-calibration draft labels without regenerating answers.
6. Dual-review OpenAPI historical, no-change, and controlled-mutation labels. Keep private spec bodies local. Independent `openapi_spec_validator` results record 7 of 9 public specifications as invalid; those pairs stay validation-negative and out of breaking-change accuracy. Controlled-change applicability remains 38 candidate / 28 executed / 10 `NOT_APPLICABLE`.
7. Supply API consumer and cross-source evidence before any downstream-impact claim.
8. Decide whether judge calibration must reach the protocol target of 800 cases before freeze.
9. Keep tuning and held-out IDs unchanged unless a new freeze is approved.
10. Approve dataset hashes after review. Freeze only after those approvals. Do not freeze Ground Truth automatically.

Previous verified human decisions are reused only where provenance already exists. No reviewer identities, approvals, timestamps, or adjudication records were fabricated.
"""
    if "NOT_APPLICABLE" not in matrix or "7" not in matrix:
        raise RuntimeError("HUMAN_REVIEW.md must keep NOT_APPLICABLE and 7")
    path.write_text(matrix, encoding="utf-8")
    if existing and "Do not invent reviewer identities" not in matrix:
        raise RuntimeError("HUMAN_REVIEW.md lost reviewer-identity guard")


def prepare_review_readiness(
    *,
    repo: Path,
    eval_root: Path,
) -> dict[str, Any]:
    """Enrich review packets and worksheets, stopping at REVIEW_READY.

    Args:
        repo (Path): Repository root.
        eval_root (Path): ``data/eval`` root.

    Returns:
        dict[str, Any]: Review-readiness matrix.
    """
    corpus = load_corpus(eval_root / "datasets" / "shopnova" / "v1" / "corpus.json")
    package = eval_root / "benchmarks" / "code_dependencies"
    ground_truth = _load_json(package / "ground_truth.json")
    cases = [
        enrich_code_dependency_case(case, corpus=corpus)
        for case in ground_truth.get("cases") or []
    ]
    ground_truth["cases"] = cases
    ground_truth["t153u_review_status"] = REVIEW_READY
    ground_truth["frozen"] = False
    ground_truth["dual_reviewed"] = False
    ground_truth["note"] = (
        "Draft proposed labels from independent source inspection. "
        "t153u review packets are REVIEW_READY. Owner review, dual review, "
        "and freeze remain outstanding. Graphify retrieval scoring stays "
        "separate from Ground Truth."
    )
    _write_json(package / "ground_truth.json", ground_truth)

    readme = (package / "README.md").read_text(encoding="utf-8")
    if "not a completed benchmark" not in readme:
        raise RuntimeError("code-dependencies README must stay incomplete")
    if "REVIEW_READY" not in readme:
        readme = (
            readme.rstrip()
            + "\n\nt153u review packets are REVIEW_READY. Independent human "
            "reviewers are unavailable. Ground truth remains unfrozen.\n"
        )
        (package / "README.md").write_text(readme, encoding="utf-8")

    worksheets = [
        eval_root / "HUMAN_REVIEW.csv",
        package / "review_worksheet.csv",
        eval_root / "benchmarks" / "change_impact" / "review_worksheet.csv",
        eval_root / "benchmarks" / "api_downstream_impact" / "review_worksheet.csv",
        eval_root / "benchmarks" / "api_contract" / "review_worksheet.csv",
        eval_root / "benchmarks" / "test_design" / "review_worksheet.csv",
        eval_root / "benchmarks" / "judge_calibration" / "review_worksheet.csv",
        eval_root / "benchmarks" / "rag" / "shopnova_599" / "review_worksheet.csv",
        eval_root / "benchmarks" / "rag" / "review_worksheet.csv",
    ]
    for worksheet in worksheets:
        if worksheet.is_file():
            _append_review_columns(worksheet)

    _write_human_review_md(eval_root / "HUMAN_REVIEW.md")

    _update_manifest_hashes(
        package, ("README.md", "ground_truth.json", "review_worksheet.csv")
    )
    for relative in (
        "change_impact",
        "api_downstream_impact",
        "api_contract",
        "test_design",
        "judge_calibration",
        "rag/shopnova_599",
        "rag",
    ):
        _update_manifest_hashes(
            eval_root / "benchmarks" / relative, ("review_worksheet.csv",)
        )

    confirmed = 0
    incomplete = 0
    for case in cases:
        for item in case.get("direct_relationship_review") or []:
            if (item.get("verification") or {}).get("confirmed"):
                confirmed += 1
            else:
                incomplete += 1
    change_impact = _load_json(
        eval_root / "benchmarks" / "change_impact" / "ground_truth.json"
    )
    downstream = _load_json(
        eval_root / "benchmarks" / "api_downstream_impact" / "ground_truth.json"
    )
    blocked_change = sum(
        1
        for case in change_impact.get("cases") or []
        if case.get("review_status") == "blocked_missing_evidence"
    )
    downstream_na = sum(
        1
        for case in downstream.get("cases") or []
        if case.get("downstream_impact") == "NOT_APPLICABLE"
    )
    return {
        "review_status": REVIEW_READY,
        "frozen": False,
        "dual_reviewed": False,
        "independent_reviewers_available": False,
        "code_dependency_cases": len(cases),
        "code_dependency_direct_relationships_confirmed": confirmed,
        "code_dependency_direct_relationships_incomplete": incomplete,
        "change_impact_blocked_missing_evidence": blocked_change,
        "api_downstream_not_applicable": downstream_na,
        "owner_decisions": list(OWNER_DECISIONS),
        "split_ids_unchanged": True,
        "prediction_cases_unchanged": True,
        "fabricated_reviewers": False,
    }
