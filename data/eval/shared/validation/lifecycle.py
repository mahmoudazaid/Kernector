"""Ground-truth approval and freeze lifecycle checks.

Supports draft -> dual_reviewed -> approved -> frozen. ``gt_freeze_id`` is
allowed only after reviewer, adjudication, owner, evidence, corpus
integrity, eligibility, and content-hash gates pass. Current draft packages
stay unapproved. Planning-time Change Impact Analysis additionally requires
the existing 30 eligible-core-case floor; other benchmarks may freeze with
fewer eligible cases when the remaining freeze gates pass.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared.loaders.dataset import DRIFT_STATUS
from shared.scoring.scoring import MIN_CASES_FOR_GO
from shared.validation.eligibility import planning_snapshot_reconstructable


class PackageValidationError(ValueError):
    """Raised when a draft benchmark package fails a layout or gate check."""


def load_json(path: Path) -> Any:
    """Load a JSON document.

    Args:
        path (Path): JSON file.

    Returns:
        Any: Parsed JSON value.
    """
    return json.loads(path.read_text(encoding="utf-8"))


LIFECYCLE_STATUSES = frozenset(
    {"draft", "dual_reviewed", "approved", "frozen", "committed_suite"}
)
FREEZE_STATUSES = frozenset({"approved", "frozen"})
REVIEW_DECISIONS = frozenset({"approve", "reject"})
COMPLETED_REVIEW_STATUSES = frozenset({"dual_reviewed", "approved", "frozen"})
DATASET_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
SPEC_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PACKAGE_DOCUMENTS = ("cases.json", "ground_truth.json", "manifest.json")
CHANGE_IMPACT_LABEL_FIELDS = frozenset(
    {
        "expected_impacted_work_items",
        "expected_impacted_requirements",
        "expected_conflicts",
        "expected_regression_risks",
        "core_dimensions",
        "planning_snapshot",
    }
)
CROSS_FILE_FIELDS = (
    "approval_status",
    "dual_reviewed",
    "frozen",
    "gt_freeze_id",
    "dataset_id",
    "dataset_sha256",
    "eligible_core_count",
)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of file bytes.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assert_corpus_hash_integrity(
    meta: dict[str, Any], *, observed_sha256: str
) -> None:
    """Validate observed corpus bytes against recorded and approved hashes.

    Draft or drifted datasets may keep an observed hash that differs from a
    previously approved pin. An ``approved`` status requires the observed hash
    to equal ``approved_corpus_sha256``.

    Args:
        meta (dict[str, Any]): Dataset metadata.
        observed_sha256 (str): SHA-256 of the corpus bytes on disk.

    Raises:
        PackageValidationError: If hashes or approval status are inconsistent.
    """
    recorded = str(meta.get("corpus_sha256") or "")
    if observed_sha256 != recorded:
        raise PackageValidationError("corpus hash does not match dataset_meta")
    status = str(meta.get("integrity_status") or "")
    approved = str(meta.get("approved_corpus_sha256") or "")
    if status == "approved":
        if not approved:
            raise PackageValidationError(
                "approved corpus requires approved_corpus_sha256"
            )
        if observed_sha256 != approved:
            raise PackageValidationError(
                "approved corpus hash does not match observed bytes"
            )
        return
    if status == DRIFT_STATUS:
        if approved and observed_sha256 == approved:
            raise PackageValidationError(
                "drift status is inconsistent with a matching approved hash"
            )
        return
    if status in {"", "draft", "unapproved"}:
        return
    raise PackageValidationError(f"unsupported corpus integrity_status={status!r}")


def _reviewers(payload: dict[str, Any]) -> list[dict[str, Any]]:
    reviewers = payload.get("reviewers")
    if not isinstance(reviewers, list):
        return []
    return [item for item in reviewers if isinstance(item, dict)]


def _parse_aware_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _assert_frozen_planning_snapshot(
    *,
    package_dir: Path,
    case_id: str,
    case_row: dict[str, Any],
    snapshot: Any,
) -> None:
    case_cutoff = _parse_aware_timestamp(case_row.get("evidence_cutoff_at"))
    if case_cutoff is None:
        raise PackageValidationError(
            f"{package_dir}:{case_id} freeze requires a timezone-aware evidence cutoff"
        )
    if not isinstance(snapshot, dict):
        raise PackageValidationError(
            f"{package_dir}:{case_id} freeze requires reconstructable planning snapshot"
        )
    snapshot_cutoff = _parse_aware_timestamp(snapshot.get("evidence_cutoff_at"))
    revision_at = _parse_aware_timestamp(snapshot.get("revision_at"))
    if snapshot_cutoff is None or revision_at is None:
        raise PackageValidationError(
            f"{package_dir}:{case_id} freeze requires timezone-aware snapshot cutoff "
            "and revision timestamps"
        )
    if snapshot_cutoff != case_cutoff:
        raise PackageValidationError(
            f"{package_dir}:{case_id} case and snapshot evidence cutoffs are contradictory"
        )
    if revision_at > case_cutoff:
        raise PackageValidationError(
            f"{package_dir}:{case_id} snapshot revision occurs after the case evidence cutoff"
        )
    if not planning_snapshot_reconstructable(snapshot):
        raise PackageValidationError(
            f"{package_dir}:{case_id} freeze requires reconstructable planning snapshot"
        )
    origin = str(snapshot.get("snapshot_origin") or "").strip()
    if origin != "historical_revision":
        raise PackageValidationError(
            f"{package_dir}:{case_id} freeze requires snapshot_origin historical_revision"
        )


def _assert_review_decision(decision: str, *, label: str, role: str) -> None:
    if decision not in REVIEW_DECISIONS:
        raise PackageValidationError(
            f"{label} {role} decision {decision!r} is not in the review vocabulary"
        )


def _assert_distinct_recorded_reviewers(payload: dict[str, Any], *, label: str) -> None:
    reviewers = _reviewers(payload)
    if len(reviewers) < 2:
        raise PackageValidationError(f"{label} requires two recorded reviewers")
    identities: list[str] = []
    decisions: list[str] = []
    for reviewer in reviewers:
        identity = str(reviewer.get("reviewer_id") or "").strip()
        decision = str(reviewer.get("decision") or "").strip()
        recorded_at = str(reviewer.get("recorded_at") or "").strip()
        if not identity:
            raise PackageValidationError(f"{label} reviewer identity is required")
        if not decision:
            raise PackageValidationError(f"{label} reviewer decision is required")
        _assert_review_decision(decision, label=label, role="reviewer")
        if not recorded_at:
            raise PackageValidationError(f"{label} reviewer timestamp is required")
        if _parse_aware_timestamp(recorded_at) is None:
            raise PackageValidationError(
                f"{label} reviewer timestamp is invalid"
            )
        identities.append(identity)
        decisions.append(decision)
    if len(set(identities)) != len(identities):
        raise PackageValidationError(f"{label} reviewers must be distinct")
    unique_decisions = set(decisions)
    if len(unique_decisions) > 1:
        adjudication = payload.get("adjudication")
        if not isinstance(adjudication, dict):
            raise PackageValidationError(f"{label} disagreement requires adjudication")
        adjudicator = str(adjudication.get("adjudicator") or "").strip()
        decision = str(adjudication.get("adjudication_decision") or "").strip()
        if not adjudicator or not decision:
            raise PackageValidationError(
                f"{label} disagreement requires recorded adjudication"
            )
        _assert_review_decision(decision, label=label, role="adjudication")
        adjudication_at = str(adjudication.get("recorded_at") or "").strip()
        if not adjudication_at:
            raise PackageValidationError(
                f"{label} adjudication timestamp is required"
            )
        if _parse_aware_timestamp(adjudication_at) is None:
            raise PackageValidationError(
                f"{label} adjudication timestamp is invalid"
            )


def _freeze_outcome(payload: dict[str, Any]) -> str:
    reviewers = _reviewers(payload)
    decisions = {str(item.get("decision") or "").strip() for item in reviewers}
    if len(decisions) > 1:
        adjudication = payload.get("adjudication")
        if isinstance(adjudication, dict):
            return str(adjudication.get("adjudication_decision") or "").strip()
        return ""
    if len(decisions) == 1:
        return next(iter(decisions))
    return ""


def _assert_approving_review_outcome(payload: dict[str, Any], *, label: str) -> None:
    outcome = _freeze_outcome(payload)
    if outcome != "approve":
        raise PackageValidationError(
            f"{label} matching reject or non-approving decisions cannot freeze"
        )


def _assert_owner_and_integrity(payload: dict[str, Any], *, label: str) -> None:
    owner = payload.get("owner_approval")
    if not isinstance(owner, dict) or owner.get("approved") is not True:
        raise PackageValidationError(f"{label} requires owner approval")
    if not str(owner.get("approver_id") or "").strip():
        raise PackageValidationError(f"{label} owner approver_id is required")
    recorded_at = str(owner.get("recorded_at") or "").strip()
    if not recorded_at:
        raise PackageValidationError(f"{label} owner approval timestamp is required")
    if _parse_aware_timestamp(recorded_at) is None:
        raise PackageValidationError(
            f"{label} owner approval timestamp is invalid"
        )
    evidence = payload.get("evidence_integrity")
    if not isinstance(evidence, dict):
        raise PackageValidationError(f"{label} requires evidence integrity records")
    dataset_sha = str(evidence.get("dataset_sha256") or "").strip()
    approved_sha = str(evidence.get("approved_corpus_sha256") or "").strip()
    status = str(evidence.get("corpus_integrity_status") or "").strip()
    if not dataset_sha or not approved_sha:
        raise PackageValidationError(f"{label} evidence hashes are required")
    if status == DRIFT_STATUS:
        raise PackageValidationError(
            f"{label} freeze blocked while corpus hash drift awaits reapproval"
        )
    if status != "approved":
        raise PackageValidationError(
            f"{label} freeze requires corpus_integrity_status=approved"
        )
    if dataset_sha != approved_sha:
        raise PackageValidationError(
            f"{label} approved corpus hash does not match dataset hash"
        )


def _case_records(payload: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(payload.get("cases"), list):
        return [item for item in payload["cases"] if isinstance(item, dict)]
    records: list[dict[str, Any]] = []
    for key in (
        "historical_pairs",
        "no_change_pairs",
        "controlled_mutations",
        "controlled_pairs",
    ):
        value = payload.get(key)
        if isinstance(value, list):
            records.extend(item for item in value if isinstance(item, dict))
        elif isinstance(value, dict) and isinstance(value.get("pairs"), list):
            records.extend(item for item in value["pairs"] if isinstance(item, dict))
    return records


def _case_id(record: dict[str, Any]) -> str:
    for key in ("case_id", "pair_id", "id"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    raise PackageValidationError("reviewed case identity is missing")


def _case_ids(payload: dict[str, Any], *, label: str) -> list[str]:
    ids = [_case_id(item) for item in _case_records(payload)]
    if len(ids) != len(set(ids)):
        raise PackageValidationError(f"{label} reviewed case identities must be unique")
    return ids


def _eval_root_for(package_dir: Path) -> Path:
    current = package_dir.resolve()
    for candidate in (current.parent, *current.parents):
        if (candidate / "datasets").is_dir():
            return candidate
    raise PackageValidationError(
        f"{package_dir} freeze requires dataset bytes next to the package"
    )


def _dataset_dir(eval_root: Path, dataset_id: str) -> Path:
    parts = dataset_id.split(".")
    if (
        len(parts) != 4
        or parts[0] != "kernector"
        or parts[1] != "datasets"
        or DATASET_COMPONENT.fullmatch(parts[2]) is None
        or DATASET_COMPONENT.fullmatch(parts[3]) is None
    ):
        raise PackageValidationError(
            f"freeze dataset_id={dataset_id!r} cannot be resolved to dataset bytes"
        )
    dataset_dir = (eval_root / "datasets" / parts[2] / parts[3]).resolve()
    datasets_root = (eval_root / "datasets").resolve()
    if datasets_root not in dataset_dir.parents and dataset_dir != datasets_root:
        raise PackageValidationError(
            f"freeze dataset_id={dataset_id!r} cannot be resolved to dataset bytes"
        )
    return dataset_dir


def _consistent_field(
    documents: dict[str, dict[str, Any]], field: str, *, package_dir: Path
) -> Any:
    values = [documents[name].get(field) for name in PACKAGE_DOCUMENTS]
    first = values[0]
    if any(value != first for value in values[1:]):
        raise PackageValidationError(
            f"{package_dir} {field} is inconsistent across package files"
        )
    return first


def _is_change_impact_package(
    package_dir: Path, documents: dict[str, dict[str, Any]]
) -> bool:
    if package_dir.name == "change_impact":
        return True
    for name in PACKAGE_DOCUMENTS:
        payload = documents[name]
        if payload.get("required_eligible_core_floor") == MIN_CASES_FOR_GO:
            return True
        schema = str(payload.get("schema_version") or "")
        if ".change_impact." in schema or schema.endswith("change_impact"):
            return True
        protocol = str(payload.get("protocol") or "")
        if "734-planning-time-change-impact" in protocol:
            return True
    for name in ("cases.json", "ground_truth.json"):
        for record in _case_records(documents[name]):
            if CHANGE_IMPACT_LABEL_FIELDS.intersection(record):
                return True
    return False


def _nonempty_refs(value: Any) -> bool:
    if not isinstance(value, list) or not value:
        return False
    return all(isinstance(item, str) and item.strip() for item in value)


def _assert_hash_binding(
    payload: dict[str, Any],
    *,
    label: str,
    dataset_sha256: str,
    ground_truth_sha256: str | None,
) -> None:
    for reviewer in _reviewers(payload):
        if str(reviewer.get("dataset_sha256") or "") != dataset_sha256:
            raise PackageValidationError(
                f"{label} reviewer records must bind the reviewed dataset hash"
            )
        if ground_truth_sha256 is not None and str(
            reviewer.get("ground_truth_sha256") or ""
        ) != ground_truth_sha256:
            raise PackageValidationError(
                f"{label} reviewer records must bind the reviewed ground-truth hash"
            )
    owner = payload.get("owner_approval")
    if not isinstance(owner, dict):
        raise PackageValidationError(f"{label} requires owner approval")
    if str(owner.get("dataset_sha256") or "") != dataset_sha256:
        raise PackageValidationError(
            f"{label} owner approval must bind the reviewed dataset hash"
        )
    if ground_truth_sha256 is not None and str(
        owner.get("ground_truth_sha256") or ""
    ) != ground_truth_sha256:
        raise PackageValidationError(
            f"{label} owner approval must bind the reviewed ground-truth hash"
        )


def _assert_dataset_bytes(
    *,
    package_dir: Path,
    dataset_id: str,
    recorded_sha256: str,
) -> str:
    eval_root = _eval_root_for(package_dir)
    dataset_dir = _dataset_dir(eval_root, dataset_id)
    meta_path = dataset_dir / "dataset_meta.json"
    if not meta_path.is_file():
        raise PackageValidationError(
            f"{package_dir} freeze requires trusted dataset metadata bytes"
        )
    meta = load_json(meta_path)
    if not isinstance(meta, dict):
        raise PackageValidationError(
            f"{package_dir} dataset_meta.json must be an object"
        )
    meta_id = str(meta.get("dataset_id") or "").strip()
    if not meta_id or meta_id != dataset_id:
        raise PackageValidationError(
            f"{package_dir} dataset_id does not match trusted dataset metadata"
        )
    corpus_path = dataset_dir / "corpus.json"
    if corpus_path.is_file():
        observed = sha256_file(corpus_path)
        assert_corpus_hash_integrity(meta, observed_sha256=observed)
        if str(meta.get("integrity_status") or "") != "approved":
            raise PackageValidationError(
                f"{package_dir} freeze requires approved dataset integrity"
            )
        if observed != recorded_sha256:
            raise PackageValidationError(
                f"{package_dir} dataset hash does not match actual dataset bytes"
            )
        approved = str(meta.get("approved_corpus_sha256") or "")
        if approved != recorded_sha256:
            raise PackageValidationError(
                f"{package_dir} approved corpus hash does not match dataset hash"
            )
        return observed
    spec_hashes = meta.get("spec_sha256")
    specs_dir = dataset_dir / "specs"
    if isinstance(spec_hashes, dict) and spec_hashes and specs_dir.is_dir():
        listed: set[str] = set()
        for name, expected in spec_hashes.items():
            spec_name = str(name)
            if SPEC_FILENAME.fullmatch(spec_name) is None or ".." in spec_name:
                raise PackageValidationError(
                    f"{package_dir} OpenAPI spec path is not allowed: {spec_name}"
                )
            spec_path = (specs_dir / spec_name).resolve()
            if specs_dir.resolve() not in spec_path.parents:
                raise PackageValidationError(
                    f"{package_dir} OpenAPI spec path is not allowed: {spec_name}"
                )
            if not spec_path.is_file():
                raise PackageValidationError(
                    f"{package_dir} freeze requires OpenAPI spec bytes for {spec_name}"
                )
            if sha256_file(spec_path) != str(expected):
                raise PackageValidationError(
                    f"{package_dir} OpenAPI spec hash does not match dataset bytes"
                )
            listed.add(spec_name)
        on_disk = {path.name for path in specs_dir.iterdir() if path.is_file()}
        if on_disk != listed:
            raise PackageValidationError(
                f"{package_dir} freeze requires hashes for every OpenAPI spec"
            )
        trusted = str(meta.get("manifest_sha256") or "").strip()
        if not trusted:
            raise PackageValidationError(
                f"{package_dir} freeze requires trusted OpenAPI dataset hash"
            )
        dataset_manifest = dataset_dir / "manifest.json"
        if not dataset_manifest.is_file():
            raise PackageValidationError(
                f"{package_dir} freeze requires dataset manifest bytes"
            )
        observed_manifest = sha256_file(dataset_manifest)
        if observed_manifest != trusted:
            raise PackageValidationError(
                f"{package_dir} dataset hash does not match actual dataset bytes"
            )
        if observed_manifest != recorded_sha256:
            raise PackageValidationError(
                f"{package_dir} dataset hash does not match actual dataset bytes"
            )
        if str(meta.get("integrity_status") or "") != "approved":
            raise PackageValidationError(
                f"{package_dir} freeze requires approved dataset integrity"
            )
        approved = str(meta.get("approved_corpus_sha256") or "")
        if approved != recorded_sha256:
            raise PackageValidationError(
                f"{package_dir} approved corpus hash does not match dataset hash"
            )
        return observed_manifest
    raise PackageValidationError(
        f"{package_dir} freeze requires dataset corpus bytes"
    )


def _assert_content_hashes(
    package_dir: Path, documents: dict[str, dict[str, Any]]
) -> str:
    ground_truth_sha256 = sha256_file(package_dir / "ground_truth.json")
    cases_sha256 = sha256_file(package_dir / "cases.json")
    for name in ("cases.json", "manifest.json"):
        evidence = documents[name].get("evidence_integrity")
        if not isinstance(evidence, dict):
            raise PackageValidationError(
                f"{package_dir}/{name} requires evidence integrity records"
            )
        recorded = str(evidence.get("ground_truth_sha256") or "").strip()
        if recorded != ground_truth_sha256:
            raise PackageValidationError(
                f"{package_dir}/{name} ground-truth hash does not match file bytes"
            )
    files = documents["manifest.json"].get("files")
    if not isinstance(files, dict):
        raise PackageValidationError(
            f"{package_dir}/manifest.json freeze requires file hashes"
        )
    if str(files.get("ground_truth.json") or "") != ground_truth_sha256:
        raise PackageValidationError(
            f"{package_dir}/manifest.json ground-truth hash does not match file bytes"
        )
    if str(files.get("cases.json") or "") != cases_sha256:
        raise PackageValidationError(
            f"{package_dir}/manifest.json cases hash does not match file bytes"
        )
    return ground_truth_sha256


def _assert_case_eligibility(
    *,
    package_dir: Path,
    cases: dict[str, Any],
    labels: dict[str, Any],
    change_impact: bool,
) -> int:
    case_rows = {_case_id(item): item for item in _case_records(cases)}
    label_rows = {_case_id(item): item for item in _case_records(labels)}
    if set(case_rows) != set(label_rows):
        raise PackageValidationError(
            f"{package_dir} reviewed case identities are inconsistent"
        )
    eligible_count = 0
    for case_id, label in label_rows.items():
        review_status = str(label.get("review_status") or "").strip()
        reviewer_a = str(label.get("reviewer_a") or "").strip()
        reviewer_b = str(label.get("reviewer_b") or "").strip()
        if (
            review_status not in COMPLETED_REVIEW_STATUSES
            or not reviewer_a
            or not reviewer_b
            or reviewer_a == reviewer_b
        ):
            raise PackageValidationError(
                f"{package_dir}:{case_id} freeze requires completed case reviews"
            )
        if change_impact:
            eligible = label.get("eligible_core") is True
        else:
            eligible = (
                label.get("eligible_core") is True or label.get("eligible") is True
            )
        if not eligible:
            continue
        eligible_count += 1
        evidence_ok = _nonempty_refs(label.get("outcome_evidence_refs")) or _nonempty_refs(
            label.get("evidence_refs")
        )
        if not evidence_ok:
            raise PackageValidationError(
                f"{package_dir}:{case_id} freeze requires outcome evidence"
            )
        if not change_impact:
            continue
        case_row = case_rows[case_id]
        snapshot = case_row.get("planning_snapshot")
        _assert_frozen_planning_snapshot(
            package_dir=package_dir,
            case_id=case_id,
            case_row=case_row,
            snapshot=snapshot,
        )
    return eligible_count


def _assert_frozen_package(
    package_dir: Path, documents: dict[str, dict[str, Any]]
) -> None:
    for field in CROSS_FILE_FIELDS:
        _consistent_field(documents, field, package_dir=package_dir)
    case_ids = _case_ids(documents["cases.json"], label=f"{package_dir}/cases.json")
    label_ids = _case_ids(
        documents["ground_truth.json"], label=f"{package_dir}/ground_truth.json"
    )
    if sorted(case_ids) != sorted(label_ids):
        raise PackageValidationError(
            f"{package_dir} reviewed case identities are inconsistent"
        )
    dataset_id = str(documents["cases.json"].get("dataset_id") or "").strip()
    if not dataset_id:
        raise PackageValidationError(f"{package_dir} freeze requires dataset_id")
    recorded_dataset_sha = str(
        documents["cases.json"].get("dataset_sha256") or ""
    ).strip()
    if not recorded_dataset_sha:
        raise PackageValidationError(f"{package_dir} freeze requires dataset hash")
    observed = _assert_dataset_bytes(
        package_dir=package_dir,
        dataset_id=dataset_id,
        recorded_sha256=recorded_dataset_sha,
    )
    for name in PACKAGE_DOCUMENTS:
        evidence = documents[name].get("evidence_integrity")
        if not isinstance(evidence, dict):
            raise PackageValidationError(
                f"{package_dir}/{name} requires evidence integrity records"
            )
        if str(evidence.get("dataset_sha256") or "") != observed:
            raise PackageValidationError(
                f"{package_dir}/{name} evidence hash does not match dataset bytes"
            )
        if str(documents[name].get("dataset_sha256") or "") != observed:
            raise PackageValidationError(
                f"{package_dir}/{name} dataset hash does not match actual dataset bytes"
            )
    ground_truth_sha256 = _assert_content_hashes(package_dir, documents)
    _assert_hash_binding(
        documents["ground_truth.json"],
        label=f"{package_dir}/ground_truth.json",
        dataset_sha256=observed,
        ground_truth_sha256=None,
    )
    for name in ("cases.json", "manifest.json"):
        _assert_hash_binding(
            documents[name],
            label=f"{package_dir}/{name}",
            dataset_sha256=observed,
            ground_truth_sha256=ground_truth_sha256,
        )
    change_impact = _is_change_impact_package(package_dir, documents)
    eligible_count = _assert_case_eligibility(
        package_dir=package_dir,
        cases=documents["cases.json"],
        labels=documents["ground_truth.json"],
        change_impact=change_impact,
    )
    recorded_count = documents["cases.json"].get("eligible_core_count")
    if recorded_count != eligible_count:
        raise PackageValidationError(
            f"{package_dir} eligible_core_count does not match eligible cases"
        )
    if eligible_count < 1:
        raise PackageValidationError(
            f"{package_dir} freeze requires at least one eligible core case"
        )
    if change_impact and eligible_count < MIN_CASES_FOR_GO:
        raise PackageValidationError(
            f"{package_dir} change impact freeze requires {MIN_CASES_FOR_GO} "
            "eligible core cases"
        )


def assert_package_lifecycle(package_dir: Path) -> None:
    """Validate approval and freeze fields for one package.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If lifecycle gates fail.
    """
    documents: dict[str, dict[str, Any]] = {}
    freeze_claimed = False
    for name in PACKAGE_DOCUMENTS:
        payload = load_json(package_dir / name)
        if not isinstance(payload, dict):
            raise PackageValidationError(f"{package_dir}/{name} must be an object")
        documents[name] = payload
        approval = str(payload.get("approval_status") or "draft")
        frozen = payload.get("frozen") is True
        dual = payload.get("dual_reviewed") is True
        freeze_id = payload.get("gt_freeze_id")
        label = f"{package_dir}/{name}"
        if approval not in LIFECYCLE_STATUSES:
            raise PackageValidationError(
                f"{label} approval_status={approval!r} is not a lifecycle status"
            )
        if approval == "committed_suite" and frozen:
            raise PackageValidationError(
                f"{label} committed_suite must not also claim freeze"
            )
        if frozen and not dual:
            raise PackageValidationError(f"{label} frozen without dual review")
        if approval == "frozen" and not frozen:
            raise PackageValidationError(
                f"{label} approval_status='frozen' requires frozen=true"
            )
        if frozen and approval != "frozen":
            raise PackageValidationError(
                f"{label} frozen=true requires approval_status='frozen'"
            )
        if approval in {"approved", "frozen", "dual_reviewed"} and not dual:
            raise PackageValidationError(
                f"{label} approval_status={approval!r} without dual review"
            )
        needs_freeze_gates = frozen or approval in FREEZE_STATUSES or bool(freeze_id)
        if approval in {"draft", "committed_suite"} and freeze_id:
            raise PackageValidationError(
                f"{label} must not set gt_freeze_id before approval"
            )
        if approval == "dual_reviewed" and freeze_id:
            raise PackageValidationError(
                f"{label} must not set gt_freeze_id before approval"
            )
        if needs_freeze_gates:
            if not freeze_id or not isinstance(freeze_id, str) or not freeze_id.strip():
                raise PackageValidationError(f"{label} freeze requires gt_freeze_id")
            _assert_distinct_recorded_reviewers(payload, label=label)
            _assert_approving_review_outcome(payload, label=label)
            _assert_owner_and_integrity(payload, label=label)
            freeze_claimed = True
        elif approval == "dual_reviewed":
            _assert_distinct_recorded_reviewers(payload, label=label)
    if freeze_claimed:
        _assert_frozen_package(package_dir, documents)
