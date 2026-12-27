"""CLI helpers to capture ShopNova and dependency source snapshots."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from shared.snapshots.policy import policy_record, posix_relative
from shared.snapshots.source_snapshot import (
    SnapshotError,
    capture_source_snapshot,
    content_tree_hash,
    dump_json,
    inspect_working_tree,
    inventory_source_tree,
    verify_archive_matches_manifest,
)

EVAL_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOTS = {
    "shopnova": Path(
        os.environ.get(
            "SHOPNOVA_SOURCE_ROOT",
            "/Users/oie/development/shopnova-erp/apps/shopnova",
        )
    ),
    "erpnext": Path(
        os.environ.get(
            "ERPNEXT_SOURCE_ROOT",
            "/Users/oie/development/shopnova-erp/frappe_docker/development/"
            "frappe-bench/apps/erpnext",
        )
    ),
    "frappe": Path(
        os.environ.get(
            "FRAPPE_SOURCE_ROOT",
            "/Users/oie/development/shopnova-erp/frappe_docker/development/"
            "frappe-bench/apps/frappe",
        )
    ),
}

PINS = {
    "shopnova": "e582e48bf52167e8f7a43f782766b972b5d7cfec",
    "erpnext": "316a03a7b660b672b40f23c75c920128a924669e",
    "frappe": "314dec450f578db4f4cd1987b152563648b32010",
}

IDENTITIES = {
    "shopnova": "shopnova-erp/apps/shopnova",
    "erpnext": "shopnova-erp/frappe_docker/development/frappe-bench/apps/erpnext",
    "frappe": "shopnova-erp/frappe_docker/development/frappe-bench/apps/frappe",
}


def snapshot_paths(eval_root: Path, dataset: str, version: str = "v1") -> dict[str, Path]:
    """Return committed manifest and private archive paths.

    Args:
        eval_root (Path): ``data/eval`` root.
        dataset (str): Dataset name.
        version (str): Snapshot version.

    Returns:
        dict[str, Path]: Manifest and archive paths.
    """
    return {
        "manifest": eval_root
        / "datasets"
        / dataset
        / "source_snapshots"
        / version
        / "manifest.json",
        "archive": eval_root
        / "datasets"
        / "private"
        / dataset
        / "source_snapshots"
        / version
        / "source.zip",
    }


def capture_dataset_snapshot(
    dataset: str,
    *,
    eval_root: Path = EVAL_ROOT,
    source_root: Path | None = None,
    version: str = "v1",
) -> dict[str, Any]:
    """Capture one dataset snapshot from the local working tree.

    Args:
        dataset (str): ``shopnova`` or ``erpnext``.
        eval_root (Path): Evaluation root.
        source_root (Path | None): Override source tree.
        version (str): Snapshot version.

    Returns:
        dict[str, Any]: Written manifest.
    """
    root = source_root or DEFAULT_ROOTS[dataset]
    paths = snapshot_paths(eval_root, dataset, version)
    snapshot_id = f"kernector.datasets.{dataset}.source_snapshot.{version}"
    return capture_source_snapshot(
        source_root=root,
        repo_root=root,
        snapshot_id=snapshot_id,
        version=version,
        repository_identity=IDENTITIES[dataset],
        manifest_path=paths["manifest"],
        archive_path=paths["archive"],
        provenance={
            "recorded_commit_before_snapshot": PINS[dataset],
            "capture_reason": "working_tree_source_not_identified_by_git_head",
        },
        archive_relative_path=(
            f"datasets/private/{dataset}/source_snapshots/{version}/source.zip"
        ),
    )


def write_clean_pin(
    dataset: str,
    *,
    eval_root: Path = EVAL_ROOT,
    source_root: Path | None = None,
    version: str = "v1",
) -> dict[str, Any]:
    """Record a clean dependency pin after verifying HEAD and working tree.

    Args:
        dataset (str): Dependency dataset name.
        eval_root (Path): Evaluation root.
        source_root (Path | None): Override source tree.
        version (str): Pin version.

    Returns:
        dict[str, Any]: Pin record.

    Raises:
        SnapshotError: If HEAD mismatches or the working tree is dirty.
    """
    root = source_root or DEFAULT_ROOTS[dataset]
    working_tree = inspect_working_tree(root)
    expected = PINS[dataset]
    if working_tree["git_head"] != expected:
        raise SnapshotError(
            f"{dataset} HEAD {working_tree['git_head']} != pin {expected}"
        )
    if working_tree["working_tree_dirty"]:
        raise SnapshotError(
            f"{dataset} working tree is dirty; capture a source snapshot instead of pinning HEAD"
        )
    files = inventory_source_tree(root, working_tree=working_tree)
    record = {
        "schema_version": "kernector.datasets.source_pin.v1",
        "pin_id": f"kernector.datasets.{dataset}.source_pin.{version}",
        "version": version,
        "repository_identity": IDENTITIES[dataset],
        "git_head": working_tree["git_head"],
        "working_tree_dirty": False,
        "file_count": len(files),
        "content_tree_sha256": content_tree_hash(files),
        "file_hashes": {item["path"]: item["sha256"] for item in files},
        "provenance": {
            "source": "clean_git_head",
            "hash_scope": "pinned_source_tree_bytes",
        },
    }
    record["inclusion_exclusion_policy"] = policy_record()
    dest = eval_root / "datasets" / dataset / "source_pins" / version / "verification.json"
    if dest.exists():
        raise SnapshotError(
            f"immutable pin already exists for {record['pin_id']}; create a new version"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(dump_json(record), encoding="utf-8")
    return record


def write_provenance_comparison(
    *,
    eval_root: Path,
    shopnova_manifest: dict[str, Any],
    expected_files: list[str],
) -> dict[str, Any]:
    """Write a sanitized before/after provenance comparison.

    Args:
        eval_root (Path): Evaluation root.
        shopnova_manifest (dict[str, Any]): Captured ShopNova snapshot.
        expected_files (list[str]): Ground Truth ShopNova paths.

    Returns:
        dict[str, Any]: Comparison document.
    """
    index = {item["path"]: item for item in shopnova_manifest["files"]}
    rows = []
    for raw in expected_files:
        relative = posix_relative(raw)
        record = index.get(relative)
        status = None if record is None else record.get("git_status")
        rows.append(
            {
                "path": raw,
                "present_in_snapshot": record is not None,
                "git_status": status,
                "snapshot_sha256": None if record is None else record.get("sha256"),
                "existed_in_recorded_commit": status in {"committed", "modified"},
                "content_matched_recorded_commit": status == "committed",
            }
        )
    payload = {
        "recorded_commit": PINS["shopnova"],
        "recorded_commit_identified_evaluated_source": False,
        "before": {
            "identity": "git_head",
            "matching_expected_files": 0,
            "note": "Independent inspection found 0/16 expected ShopNova files matching the recorded commit contents.",
        },
        "after": {
            "snapshot_id": shopnova_manifest["snapshot_id"],
            "content_tree_sha256": shopnova_manifest["content_tree_sha256"],
            "archive_sha256": shopnova_manifest["archive_sha256"],
            "original_git_head": shopnova_manifest["original_git_head"],
            "working_tree_dirty": shopnova_manifest["working_tree"]["working_tree_dirty"],
        },
        "expected_shopnova_files": rows,
    }
    dest = (
        eval_root
        / "datasets"
        / "shopnova"
        / "source_snapshots"
        / "v1"
        / "provenance_comparison.json"
    )
    dest.write_text(dump_json(payload), encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    """Capture snapshots from local source trees.

    Args:
        argv (list[str] | None): Optional CLI arguments.

    Returns:
        int: Process status code.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-root", type=Path, default=EVAL_ROOT)
    args = parser.parse_args(argv)
    shopnova = capture_dataset_snapshot("shopnova", eval_root=args.eval_root)
    verify_archive_matches_manifest(
        snapshot_paths(args.eval_root, "shopnova")["archive"], shopnova
    )
    erpnext_root = DEFAULT_ROOTS["erpnext"]
    erpnext_tree = inspect_working_tree(erpnext_root)
    if erpnext_tree["working_tree_dirty"] or erpnext_tree["git_head"] != PINS["erpnext"]:
        erpnext = capture_dataset_snapshot("erpnext", eval_root=args.eval_root)
        verify_archive_matches_manifest(
            snapshot_paths(args.eval_root, "erpnext")["archive"], erpnext
        )
    else:
        write_clean_pin("erpnext", eval_root=args.eval_root)
    write_clean_pin("frappe", eval_root=args.eval_root)
    print(json.dumps({"shopnova_snapshot_id": shopnova["snapshot_id"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
