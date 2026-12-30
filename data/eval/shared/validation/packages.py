"""Draft benchmark-package checks for shared evaluation ground truth.

These helpers validate layout, hashes, leakage, and freeze gates. Passing
them does not approve labels or mark a benchmark ready.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Iterable

from shared.loaders.dataset import DRIFT_STATUS, EXPECTED_OBSERVED_SHA256
from shared.schemas.freeze import FreezeContractError, validate_freeze_record
from shared.scoring.scoring import MIN_CASES_FOR_GO
from shared.validation.lifecycle import (
    PackageValidationError,
    assert_corpus_hash_integrity,
    assert_package_lifecycle,
)
from shared.validation.prediction_schema import (
    GOLD_LABEL_KEYS,
    assert_prediction_record_safe,
    workload_id_for,
)


PREDICTION_FORBIDDEN_KEYS = GOLD_LABEL_KEYS

DRAFT_PACKAGE_DIRS = (
    "rag",
    "rag/shopnova_599",
    "test_design",
    "judge_calibration",
    "code_dependencies",
    "code_dependencies/v2",
    "change_impact",
    "change_impact/v2",
    "api_contract",
    "api_contract/v2",
    "api_downstream_impact",
    "api_downstream_impact/v2",
)

REQUIRED_PACKAGE_FILES = (
    "cases.json",
    "ground_truth.json",
    "rubric.json",
    "manifest.json",
    "review_worksheet.csv",
    "README.md",
)

PRIVATE_RELATIVE_ROOTS = (
    "private",
    "datasets/private",
)


def sha256_file(path: Path) -> str:
    """Return SHA-256 hex digest of file bytes.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> Any:
    """Load a JSON document.

    Args:
        path (Path): JSON file.

    Returns:
        Any: Parsed JSON value.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def case_records(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return case objects from a package document.

    Args:
        payload (dict[str, Any]): Parsed ``cases.json`` or ``ground_truth.json``.

    Returns:
        list[dict[str, Any]]: Case objects.

    Raises:
        PackageValidationError: If no case list is present.
    """
    if isinstance(payload.get("cases"), list):
        return list(payload["cases"])
    records: list[dict[str, Any]] = []
    for key in (
        "historical_pairs",
        "no_change_pairs",
        "controlled_mutations",
        "controlled_pairs",
    ):
        value = payload.get(key)
        if isinstance(value, list):
            records.extend(value)
        elif isinstance(value, dict) and isinstance(value.get("pairs"), list):
            records.extend(value["pairs"])
    if not records:
        raise PackageValidationError("package document has no case list")
    return records


def case_id_of(record: dict[str, Any]) -> str:
    """Return the stable case identifier.

    Args:
        record (dict[str, Any]): Case or ground-truth row.

    Returns:
        str: ``case_id``, ``pair_id``, or ``id``.

    Raises:
        PackageValidationError: If no identifier is present.
    """
    for key in ("case_id", "pair_id", "id"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    raise PackageValidationError(f"case record missing id: {record!r}")


def assert_unique_ids(ids: Iterable[str], *, label: str) -> None:
    """Fail if any identifier is duplicated.

    Args:
        ids (Iterable[str]): Identifiers to check.
        label (str): Context for the error message.

    Raises:
        PackageValidationError: If a duplicate is found.
    """
    seen: set[str] = set()
    for item in ids:
        if item in seen:
            raise PackageValidationError(f"duplicate {label} id: {item}")
        seen.add(item)


def assert_case_ground_truth_consistency(package_dir: Path) -> None:
    """Require matching unique case ids in cases and ground truth.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If ids are missing, duplicated, or unmatched.
    """
    cases = case_records(load_json(package_dir / "cases.json"))
    labels = case_records(load_json(package_dir / "ground_truth.json"))
    case_ids = [case_id_of(item) for item in cases]
    label_ids = [case_id_of(item) for item in labels]
    assert_unique_ids(case_ids, label=f"{package_dir.name} cases")
    assert_unique_ids(label_ids, label=f"{package_dir.name} ground_truth")
    manifest = load_json(package_dir / "manifest.json")
    unlabeled = set(manifest.get("unlabeled_case_ids") or [])
    extra_labels = sorted(set(label_ids) - set(case_ids))
    missing_labels = sorted(set(case_ids) - set(label_ids) - unlabeled)
    if extra_labels or missing_labels:
        raise PackageValidationError(
            f"{package_dir} case/GT mismatch missing={missing_labels} extra={extra_labels}"
        )


def assert_prediction_cases_have_no_labels(
    package_dir: Path, *, evaluation_mode: str = "acceptance"
) -> None:
    """Fail if prediction inputs contain gold-label fields.

    Args:
        package_dir (Path): Benchmark package directory.
        evaluation_mode (str): ``acceptance`` or ``exploratory``. Keyword-only.
            Defaults to ``acceptance`` so current-content snapshots fail closed.

    Raises:
        PackageValidationError: If a forbidden key is present on a case, the
            snapshot origin is invalid for the evaluation mode, or the mode is
            unknown.
    """
    cases = case_records(load_json(package_dir / "cases.json"))
    workload = workload_id_for(package_dir)
    for item in cases:
        try:
            assert_prediction_record_safe(
                item,
                workload=workload,
                package_name=package_dir.name,
                evaluation_mode=evaluation_mode,
            )
        except PackageValidationError:
            raise
        except Exception as exc:
            raise PackageValidationError(str(exc)) from exc


def assert_manifest_hashes(package_dir: Path) -> None:
    """Verify manifest file hashes against committed package files.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If a listed file is missing or hash-mismatched.
    """
    manifest = load_json(package_dir / "manifest.json")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise PackageValidationError(f"{package_dir} manifest.files is required")
    for name, expected in files.items():
        path = package_dir / name
        if not path.is_file():
            raise PackageValidationError(f"{package_dir} missing hashed file {name}")
        actual = sha256_file(path)
        if actual != expected:
            raise PackageValidationError(
                f"{package_dir}/{name} hash {actual} != manifest {expected}"
            )


def assert_provenance_present(package_dir: Path) -> None:
    """Require dataset or source provenance on cases and ground truth.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If provenance fields are absent.
    """
    documents = [load_json(package_dir / name) for name in ("cases.json", "ground_truth.json", "manifest.json")]
    has_dataset = any(payload.get("dataset_id") or payload.get("dataset_path") for payload in documents)
    has_source = any(payload.get("source_path") or payload.get("source_branch") for payload in documents)
    has_link = any(
        payload.get("linked_api_benchmark") or payload.get("independent_of") for payload in documents
    )
    if not (has_dataset or has_source or has_link):
        raise PackageValidationError(f"{package_dir} missing provenance")


def assert_expected_results_present(package_dir: Path) -> None:
    """Require non-empty expected results unless a case is explicitly blocked.

    Draft packages may keep expected impacts unset only when review status or
    missing-evidence fields record why the result is not yet scorable.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If a scorable-looking row has no expected result.
    """
    labels = case_records(load_json(package_dir / "ground_truth.json"))
    for item in labels:
        status = str(item.get("status") or item.get("review_status") or "draft")
        blocked = bool(item.get("missing_evidence")) or status in {
            "draft",
            "blocked_missing_evidence",
        }
        expected_keys = [
            key
            for key in item
            if key.startswith("expected_")
            or key in {"reference_answer", "required_expected_outcomes", "impacts"}
        ]
        if expected_keys:
            continue
        if blocked:
            continue
        raise PackageValidationError(
            f"{package_dir.name}:{case_id_of(item)} missing expected results"
        )


def assert_not_frozen_without_approval(package_dir: Path) -> None:
    """Validate the draft -> dual-reviewed -> approved -> frozen lifecycle.

    ``gt_freeze_id`` is allowed only after reviewer, adjudication, owner,
    evidence, and corpus-integrity gates pass.

    Args:
        package_dir (Path): Benchmark package directory.

    Raises:
        PackageValidationError: If freeze or approval is claimed prematurely.
    """
    assert_package_lifecycle(package_dir)


def assert_dataset_hash_refs(eval_root: Path) -> None:
    """Check committed dataset hashes and recorded corpus integrity.

    Observed ShopNova bytes must match ``dataset_meta.corpus_sha256``. An
    approved corpus must also match ``approved_corpus_sha256``. Drift remains
    a current unapproved state and is not a permanent validation requirement.

    Args:
        eval_root (Path): ``data/eval`` root.

    Raises:
        PackageValidationError: If a referenced dataset hash does not match.
    """
    shopnova = eval_root / "datasets" / "shopnova" / "v1" / "corpus.json"
    rag = eval_root / "datasets" / "rag" / "v1" / "corpus.json"
    observed = sha256_file(shopnova)
    if observed != EXPECTED_OBSERVED_SHA256:
        raise PackageValidationError("ShopNova corpus hash drifted from pin")
    meta = load_json(eval_root / "datasets" / "shopnova" / "v1" / "dataset_meta.json")
    assert_corpus_hash_integrity(meta, observed_sha256=observed)
    rag_meta = load_json(eval_root / "datasets" / "rag" / "v1" / "dataset_meta.json")
    if sha256_file(rag) != rag_meta.get("corpus_sha256"):
        raise PackageValidationError("RAG corpus hash does not match dataset_meta")
    openapi_meta = load_json(eval_root / "datasets" / "openapi" / "v1" / "dataset_meta.json")
    for name, expected in openapi_meta["spec_sha256"].items():
        spec = eval_root / "datasets" / "openapi" / "v1" / "specs" / name
        if sha256_file(spec) != expected:
            raise PackageValidationError(f"OpenAPI spec hash mismatch: {name}")
    openapi_v2_meta = eval_root / "datasets" / "openapi" / "v2" / "dataset_meta.json"
    if openapi_v2_meta.is_file():
        v2_meta = load_json(openapi_v2_meta)
        for name, expected in v2_meta.get("spec_sha256", {}).items():
            spec = eval_root / "datasets" / "openapi" / "v2" / "specs" / name
            if sha256_file(spec) != expected:
                raise PackageValidationError(f"OpenAPI v2 spec hash mismatch: {name}")
            v1_copy = eval_root / "datasets" / "openapi" / "v1" / "specs" / name
            if v1_copy.is_file():
                raise PackageValidationError(f"OpenAPI v2 copied a v1 spec: {name}")


def assert_private_paths_gitignored(repo_root: Path) -> None:
    """Require private eval roots to stay gitignored and uncommitted.

    Args:
        repo_root (Path): Repository root.

    Raises:
        PackageValidationError: If a private path is tracked or not ignored.
    """
    tracked = subprocess.check_output(
        ["git", "ls-files", "data/eval/private", "data/eval/datasets/private"],
        cwd=repo_root,
        text=True,
    ).splitlines()
    allowed = {
        "data/eval/private/README.md",
        "data/eval/datasets/private/README.md",
    }
    unexpected = [path for path in tracked if path not in allowed]
    if unexpected:
        raise PackageValidationError(f"private eval files are tracked: {unexpected}")
    for relative in (
        "data/eval/private/secret.json",
        "data/eval/datasets/private/secret.yaml",
        "data/eval/datasets/private/shopnova/source_snapshots/v1/source.zip",
        "data/eval/datasets/private/erpnext/source_snapshots/v1/source.zip",
    ):
        result = subprocess.run(
            ["git", "check-ignore", "-q", relative],
            cwd=repo_root,
            check=False,
        )
        if result.returncode != 0:
            raise PackageValidationError(f"{relative} is not gitignored")


def assert_approved_freeze_blocked_while_drift() -> None:
    """Reuse the shared freeze contract: approved freeze fails while drifting.

    Raises:
        FreezeContractError: If the freeze helper does not fail closed.
        PackageValidationError: If an approved freeze is accepted during drift.
    """
    raw = {
        "freeze_id": "should-not-approve",
        "status": "approved",
        "corpus_integrity_status": DRIFT_STATUS,
        "case_set_version": "draft",
        "cluster_key": "source_id",
        "ci_method": "cluster_bootstrap",
        "gt_freeze_id": "gt-1",
        "pins": {
            "config": "A",
            "adapter_version": "test",
            "dataset_sha256": EXPECTED_OBSERVED_SHA256,
            "commit_sha": "0" * 40,
            "working_tree_dirty": False,
            "model_id": "offline",
            "model_version": "offline",
            "prompt_content_hashes": {},
            "decoding": {},
            "retrieval_limit": 1,
            "assemble_token_budget": 1,
            "case_set_version": "draft",
            "cluster_key": "source_id",
            "ci_method": "cluster_bootstrap",
            "gt_freeze_id": "gt-1",
        },
    }
    try:
        validate_freeze_record(raw)
    except FreezeContractError:
        return
    raise PackageValidationError("approved freeze was accepted while corpus drift is open")


def scoring_go_blocked_without_eligible_cases(eligible_core_count: int) -> bool:
    """Return True when the shared GO floor cannot be met.

    Args:
        eligible_core_count (int): Eligible dual-reviewed core cases.

    Returns:
        bool: True when ``eligible_core_count`` is below ``MIN_CASES_FOR_GO``.
    """
    return eligible_core_count < MIN_CASES_FOR_GO


def validate_package(eval_root: Path, relative_dir: str) -> None:
    """Run the draft-package checks for one benchmark directory.

    Args:
        eval_root (Path): ``data/eval`` root.
        relative_dir (str): Path under ``benchmarks/``.

    Raises:
        PackageValidationError: If any package check fails.
    """
    package_dir = eval_root / "benchmarks" / relative_dir
    missing = [name for name in REQUIRED_PACKAGE_FILES if not (package_dir / name).is_file()]
    if missing:
        raise PackageValidationError(f"{package_dir} missing {missing}")
    assert_case_ground_truth_consistency(package_dir)
    assert_prediction_cases_have_no_labels(package_dir)
    assert_manifest_hashes(package_dir)
    assert_provenance_present(package_dir)
    assert_expected_results_present(package_dir)
    assert_not_frozen_without_approval(package_dir)
    if relative_dir == "code_dependencies":
        from shared.validation.code_dependency_methodology import (
            assert_code_dependency_methodology,
        )

        assert_code_dependency_methodology(eval_root, package_dir)
