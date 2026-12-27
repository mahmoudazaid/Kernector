"""Bind Graphify indexes to immutable source snapshots."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from shared.snapshots.policy import posix_relative, should_include_file
from shared.snapshots.source_snapshot import (
    SnapshotError,
    content_tree_hash,
    sha256_file,
    snapshot_index,
)


class GraphifyBindingError(SnapshotError):
    """Raised when a Graphify index cannot be bound to a snapshot."""


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def graph_artifact_hash(graph_path: Path) -> str:
    """Return the SHA-256 of a Graphify graph artifact.

    Args:
        graph_path (Path): ``graph.json`` path.

    Returns:
        str: Hex digest.

    Raises:
        GraphifyBindingError: If the graph artifact is missing.
    """
    if not graph_path.is_file():
        raise GraphifyBindingError(f"graph artifact missing: {graph_path.name}")
    return sha256_file(graph_path)


def detect_stale_graphify_index(
    graphify_manifest: Mapping[str, Any],
    snapshot_manifest: Mapping[str, Any],
    source_root: Path,
) -> list[str]:
    """Return snapshot-relative paths whose bytes no longer match the snapshot.

    Args:
        graphify_manifest (Mapping[str, Any]): Graphify ``manifest.json`` object.
        snapshot_manifest (Mapping[str, Any]): Source snapshot manifest.
        source_root (Path): Tree Graphify indexed or extracted snapshot root.

    Returns:
        list[str]: Stale or missing paths.
    """
    snapshot_files = snapshot_index(snapshot_manifest)
    stale: list[str] = []
    for raw_path in graphify_manifest:
        relative = posix_relative(str(raw_path))
        record = snapshot_files.get(relative)
        file_path = source_root / relative
        if record is None:
            continue
        if not file_path.is_file():
            stale.append(relative)
            continue
        if sha256_file(file_path) != record["sha256"]:
            stale.append(relative)
    return stale


def bind_graphify_index(
    *,
    index_id: str,
    graph_dir: Path,
    snapshot_manifest: Mapping[str, Any],
    source_root: Path,
    graphify_version: str,
    extraction_config: Mapping[str, Any] | None = None,
    extraction_model: str = "",
    extraction_backend: str = "local_ast",
    indexed_at: str | None = None,
    historical: bool = False,
) -> dict[str, Any]:
    """Record a sanitized Graphify index binding against a source snapshot.

    Args:
        index_id (str): Stable index identifier.
        graph_dir (Path): Directory containing ``graphify-out``.
        snapshot_manifest (Mapping[str, Any]): Bound source snapshot.
        source_root (Path): Source tree used for hash comparison.
        graphify_version (str): Graphify version string.
        extraction_config (Mapping[str, Any] | None): Extraction flags.
        extraction_model (str): Model id when semantic extraction was used.
        extraction_backend (str): Extraction backend.
        indexed_at (str | None): Optional indexing timestamp.
        historical (bool): True when the artifact predates the snapshot.

    Returns:
        dict[str, Any]: Binding record.

    Raises:
        GraphifyBindingError: If required Graphify artifacts are missing.
    """
    out_dir = graph_dir / "graphify-out" if (graph_dir / "graphify-out").is_dir() else graph_dir
    graph_path = out_dir / "graph.json"
    manifest_path = out_dir / "manifest.json"
    build_path = out_dir / ".graphify_build.json"
    if not graph_path.is_file():
        raise GraphifyBindingError(f"{index_id} graph.json missing")
    graphify_manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        loaded = _load_json(manifest_path)
        if isinstance(loaded, dict):
            graphify_manifest = loaded
    build = _load_json(build_path) if build_path.is_file() else {}
    snapshot_files = snapshot_index(snapshot_manifest)
    indexed_paths = [posix_relative(str(path)) for path in graphify_manifest]
    covered: list[dict[str, str]] = []
    missing_from_snapshot: list[str] = []
    hash_mismatches: list[str] = []
    excluded_indexed: list[str] = []
    missing_from_disk: list[str] = []
    for relative in indexed_paths:
        record = snapshot_files.get(relative)
        if record is None:
            if should_include_file(relative):
                missing_from_snapshot.append(relative)
            else:
                excluded_indexed.append(relative)
            continue
        file_path = source_root / relative
        if not file_path.is_file():
            missing_from_disk.append(relative)
            continue
        digest = sha256_file(file_path)
        if digest != record["sha256"]:
            hash_mismatches.append(relative)
            continue
        covered.append({"path": relative, "sha256": digest})
    snapshot_code_files = [
        path
        for path in snapshot_files
        if path.endswith((".py", ".js", ".mjs", ".ts", ".tsx", ".vue"))
    ]
    missing_snapshot_code = [
        path for path in snapshot_code_files if path not in set(indexed_paths)
    ]
    stale = detect_stale_graphify_index(graphify_manifest, snapshot_manifest, source_root)
    included_bytes_match = (
        not missing_from_snapshot
        and not hash_mismatches
        and not missing_from_disk
        and not stale
        and bool(graphify_manifest)
    )
    exact = included_bytes_match and not missing_snapshot_code
    if historical:
        status = "historical_unverified"
    elif exact:
        status = "verified_against_snapshot"
    elif hash_mismatches or stale or missing_from_disk:
        status = "stale_or_mismatched"
    elif missing_from_snapshot or missing_snapshot_code:
        status = "coverage_mismatch"
    elif not graphify_manifest:
        status = "unverified"
    else:
        status = "unverified"
    timestamp = indexed_at
    if timestamp is None and graph_path.is_file():
        timestamp = datetime.fromtimestamp(graph_path.stat().st_mtime, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    config = dict(extraction_config or {})
    if isinstance(build, dict):
        config.setdefault("code_only", bool(build.get("code_only")))
    record = {
        "index_id": index_id,
        "source_snapshot_id": snapshot_manifest.get("snapshot_id"),
        "source_snapshot_content_tree_sha256": snapshot_manifest.get("content_tree_sha256"),
        "graphify_version": graphify_version,
        "extraction_configuration": config,
        "extraction_model": extraction_model,
        "extraction_backend": extraction_backend,
        "graph_artifact_sha256": graph_artifact_hash(graph_path),
        "indexed_at": timestamp,
        "source_file_coverage": {
            "indexed_file_count": len(indexed_paths),
            "covered_snapshot_file_count": len(covered),
            "missing_from_snapshot": missing_from_snapshot,
            "excluded_indexed_files": excluded_indexed,
            "hash_mismatches": hash_mismatches,
            "missing_from_disk": missing_from_disk,
            "snapshot_code_files_absent_from_index": missing_snapshot_code,
            "covered_content_tree_sha256": content_tree_hash(covered) if covered else "",
            "included_bytes_match_snapshot": included_bytes_match,
            "excluded_indexed_file_count": len(excluded_indexed),
        },
        "status": status,
        "historical": historical,
        "historical_run_contents_proven": False,
        "notes": (
            "A matching snapshot hash verifies current indexed bytes only. "
            "It does not prove the source contents of historical A-H2 runs."
        ),
    }
    encoded = json.dumps(record, sort_keys=True)
    if "/Users/" in encoded:
        raise GraphifyBindingError("graphify binding contains an absolute home path")
    return record
