"""Update code-dependency Ground Truth provenance to verified snapshots.

Labels stay draft. Case IDs, splits, expected files, and function inventories
are preserved. Graphify predictions are not used to regenerate labels.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from shared.snapshots.policy import posix_relative
from shared.snapshots.source_snapshot import (
    SnapshotError,
    dump_json,
    resolve_snapshot_path,
    snapshot_index,
    verify_ground_truth_source_references,
)

REPO_PREFIXES = ("shopnova", "erpnext", "frappe")


def _repo_for_path(path: str, fallback: str = "") -> str:
    text = posix_relative(path)
    for repo in REPO_PREFIXES:
        if text == repo or text.startswith(f"{repo}/"):
            return repo
    return fallback


def _relative_in_repo(path: str, repository: str) -> str:
    text = posix_relative(path)
    prefix = f"{repository}/"
    if text.startswith(prefix):
        return text[len(prefix) :]
    return text


def _snapshot_fields(
    repository: str,
    path: str,
    manifests: Mapping[str, Mapping[str, Any]],
    pins: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    relative = _relative_in_repo(path, repository)
    manifest = manifests.get(repository)
    if manifest is not None:
        index = snapshot_index(manifest)
        resolved = resolve_snapshot_path(path, repository, index)
        record = index.get(resolved) if resolved else None
        if record is None:
            raise SnapshotError(f"Ground Truth path missing from {repository} snapshot: {path}")
        original_head = str(manifest.get("original_git_head") or "")
        git_status = str(record.get("git_status") or "committed")
        exists_in_head = git_status != "untracked"
        return {
            "exists": True,
            "exists_in_original_git_head": exists_in_head,
            "git_status": git_status,
            "hash_scope": "source_snapshot_file_bytes",
            "original_git_head": original_head,
            "path": path,
            "repository": repository,
            "revision": original_head,
            "snapshot_id": manifest.get("snapshot_id"),
            "snapshot_sha256": record["sha256"],
            "snapshot_content_tree_sha256": manifest.get("content_tree_sha256"),
        }
    pin = pins.get(repository)
    if pin is None:
        raise SnapshotError(f"no snapshot or pin for repository {repository}")
    return {
        "exists": True,
        "exists_in_original_git_head": True,
        "git_status": "committed",
        "hash_scope": "pinned_clean_git_head",
        "original_git_head": pin.get("git_head"),
        "path": path,
        "repository": repository,
        "revision": pin.get("git_head"),
        "snapshot_id": pin.get("pin_id"),
        "snapshot_sha256": (pin.get("file_hashes") or {}).get(relative)
        or (pin.get("file_hashes") or {}).get(posix_relative(path)),
        "snapshot_content_tree_sha256": pin.get("content_tree_sha256"),
    }


def _ensure_reference(
    refs: list[dict[str, Any]],
    path: str,
    repository: str,
    manifests: Mapping[str, Mapping[str, Any]],
    pins: Mapping[str, Mapping[str, Any]],
) -> None:
    if any(str(item.get("path")) == path for item in refs):
        return
    refs.append(_snapshot_fields(repository, path, manifests, pins))


def update_ground_truth_provenance(
    ground_truth: dict[str, Any],
    *,
    manifests: Mapping[str, Mapping[str, Any]],
    pins: Mapping[str, Mapping[str, Any]] | None = None,
    source_roots: Mapping[str, Path] | None = None,
) -> dict[str, Any]:
    """Attach snapshot provenance to draft Ground Truth without changing labels.

    Args:
        ground_truth (dict[str, Any]): Existing Ground Truth document.
        manifests (Mapping[str, Mapping[str, Any]]): Snapshot manifests by repo.
        pins (Mapping[str, Mapping[str, Any]] | None): Clean dependency pins.
        source_roots (Mapping[str, Path] | None): Optional trees for line checks.

    Returns:
        dict[str, Any]: Updated Ground Truth document.

    Raises:
        SnapshotError: If a referenced source file is absent from snapshots.
    """
    pin_map = dict(pins or {})
    snapshot_block = {}
    for repo, manifest in manifests.items():
        snapshot_block[repo] = {
            "snapshot_id": manifest.get("snapshot_id"),
            "content_tree_sha256": manifest.get("content_tree_sha256"),
            "archive_sha256": manifest.get("archive_sha256"),
            "original_git_head": manifest.get("original_git_head"),
            "working_tree_dirty": bool(
                (manifest.get("working_tree") or {}).get("working_tree_dirty")
            ),
        }
    for repo, pin in pin_map.items():
        snapshot_block[repo] = {
            "snapshot_id": pin.get("pin_id"),
            "content_tree_sha256": pin.get("content_tree_sha256"),
            "original_git_head": pin.get("git_head"),
            "working_tree_dirty": bool(pin.get("working_tree_dirty")),
            "pin_kind": "clean_git_head",
        }
    ground_truth["source_snapshots"] = snapshot_block
    ground_truth["candidate_inventories_are_not_impacted_labels"] = True
    ground_truth["note"] = (
        "Draft proposed labels from independent source inspection. "
        "Source references are bound to verified source snapshots. "
        "t153u review packets are REVIEW_READY. Owner review, dual review, "
        "and freeze remain outstanding. Graphify retrieval scoring stays "
        "separate from Ground Truth."
    )
    for case in ground_truth.get("cases") or []:
        refs = list(case.get("independent_source_references") or [])
        updated_refs = []
        for ref in refs:
            path = str(ref.get("path") or "")
            repo = str(ref.get("repository") or _repo_for_path(path))
            merged = dict(ref)
            merged.update(_snapshot_fields(repo, path, manifests, pin_map))
            updated_refs.append(merged)
        cited_json: list[str] = []
        for key in (
            "direct_relationship_review",
            "transitive_relationship_review",
            "uncertain_relationship_candidates",
        ):
            for rec in case.get(key) or []:
                for field in ("source_file", "target_file"):
                    path = str(rec.get(field) or "")
                    if path.endswith(".json"):
                        cited_json.append(path)
        for path in cited_json:
            repo = _repo_for_path(path)
            if repo:
                _ensure_reference(updated_refs, path, repo, manifests, pin_map)
        case["independent_source_references"] = updated_refs
        locations = []
        for loc in case.get("source_locations") or []:
            item = dict(loc)
            path = str(item.get("file") or "")
            repo = _repo_for_path(path)
            if repo:
                fields = _snapshot_fields(repo, path, manifests, pin_map)
                item["git_status"] = fields["git_status"]
                item["snapshot_id"] = fields["snapshot_id"]
                item["snapshot_sha256"] = fields["snapshot_sha256"]
                item["original_git_head"] = fields["original_git_head"]
                item["revision"] = fields["revision"]
            locations.append(item)
        case["source_locations"] = locations
        supporting = []
        for rec in case.get("supporting_file_paths") or []:
            item = dict(rec)
            path = str(item.get("path") or "")
            repo = str(item.get("repository") or _repo_for_path(path))
            if repo and path:
                fields = _snapshot_fields(repo, path, manifests, pin_map)
                item["exists"] = True
                item["git_status"] = fields["git_status"]
                item["hash_scope"] = fields["hash_scope"]
                item["revision"] = fields["revision"]
                item["snapshot_id"] = fields["snapshot_id"]
                item.pop("source_sha256", None)
            supporting.append(item)
        case["supporting_file_paths"] = supporting
        expected = list(case.get("expected_functions") or [])
        candidate = list(case.get("candidate_function_inventory") or [])
        case["candidate_function_inventory_equals_expected"] = candidate == expected
        case["review_status"] = "draft"
        case["frozen"] = False
        case["dual_reviewed"] = False
        revisions = dict(case.get("repository_revisions") or {})
        case["repository_revisions"] = revisions
        case["source_snapshot_ids"] = {
            repo: snapshot_block[repo]["snapshot_id"] for repo in snapshot_block
        }
    ground_truth["approval_status"] = "draft"
    ground_truth["frozen"] = False
    ground_truth["dual_reviewed"] = False
    ground_truth["acceptance_grade"] = False
    if manifests:
        verify_ground_truth_source_references(
            ground_truth,
            {repo: manifest for repo, manifest in manifests.items()},
            source_roots=source_roots,
        )
    return ground_truth


def write_ground_truth(path: Path, ground_truth: Mapping[str, Any]) -> None:
    """Write Ground Truth JSON with stable formatting.

    Args:
        path (Path): Destination path.
        ground_truth (Mapping[str, Any]): Document to write.
    """
    path.write_text(
        json.dumps(ground_truth, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )


def refresh_package_manifest_hashes(package_dir: Path) -> dict[str, str]:
    """Recompute benchmark manifest file hashes after a Ground Truth update.

    Args:
        package_dir (Path): Benchmark package directory.

    Returns:
        dict[str, str]: Updated file hashes.
    """
    from shared.snapshots.source_snapshot import sha256_file

    manifest_path = package_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = dict(manifest.get("files") or {})
    for name in list(files):
        files[name] = sha256_file(package_dir / name)
    manifest["files"] = files
    snapshot_ids = {}
    gt = json.loads((package_dir / "ground_truth.json").read_text(encoding="utf-8"))
    for repo, record in (gt.get("source_snapshots") or {}).items():
        snapshot_ids[repo] = record.get("snapshot_id")
    if snapshot_ids:
        manifest["source_snapshots"] = snapshot_ids
    manifest["frozen"] = False
    manifest["dual_reviewed"] = False
    manifest["approval_status"] = "draft"
    manifest_path.write_text(dump_json(manifest), encoding="utf-8")
    return files
