"""Immutable source-snapshot capture and verification for evaluation."""

from shared.snapshots.graphify_binding import (
    GraphifyBindingError,
    bind_graphify_index,
    detect_stale_graphify_index,
)
from shared.snapshots.source_snapshot import (
    SnapshotError,
    capture_source_snapshot,
    content_tree_hash,
    detect_snapshot_mutation,
    load_snapshot_manifest,
    sha256_bytes,
    sha256_file,
    verify_archive_matches_manifest,
    verify_ground_truth_source_references,
)

__all__ = [
    "GraphifyBindingError",
    "SnapshotError",
    "bind_graphify_index",
    "capture_source_snapshot",
    "content_tree_hash",
    "detect_snapshot_mutation",
    "detect_stale_graphify_index",
    "load_snapshot_manifest",
    "sha256_bytes",
    "sha256_file",
    "verify_archive_matches_manifest",
    "verify_ground_truth_source_references",
]
