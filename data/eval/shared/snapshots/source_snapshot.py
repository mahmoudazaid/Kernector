"""Capture and verify immutable evaluation source snapshots.

Committed manifests are sanitized. Source archives stay local and gitignored.
Existing snapshot versions are immutable; content changes require a new version.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from shared.snapshots.policy import (
    policy_record,
    posix_relative,
    should_exclude_dir,
    should_include_file,
)

ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
SCHEMA_VERSION = "kernector.datasets.source_snapshot.v1"


class SnapshotError(ValueError):
    """Raised when snapshot capture or verification fails closed."""


def sha256_bytes(payload: bytes) -> str:
    """Return the SHA-256 hex digest of bytes.

    Args:
        payload (bytes): Content to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Lowercase hex digest.
    """
    return sha256_bytes(path.read_bytes())


def dump_json(payload: Mapping[str, Any]) -> str:
    """Serialize a JSON document with stable key order.

    Args:
        payload (Mapping[str, Any]): Document to serialize.

    Returns:
        str: Pretty JSON ending with a newline.
    """
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def load_snapshot_manifest(path: Path) -> dict[str, Any]:
    """Load a snapshot manifest.

    Args:
        path (Path): Manifest path.

    Returns:
        dict[str, Any]: Parsed manifest.

    Raises:
        SnapshotError: If the file is missing or not a JSON object.
    """
    if not path.is_file():
        raise SnapshotError(f"snapshot manifest missing: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SnapshotError("snapshot manifest must be a JSON object")
    return payload


def content_tree_hash(files: Iterable[Mapping[str, Any]]) -> str:
    """Hash a sorted inventory of relative paths and file digests.

    Args:
        files (Iterable[Mapping[str, Any]]): File records with ``path`` and ``sha256``.

    Returns:
        str: Aggregate content-tree SHA-256.
    """
    lines = [
        f"{posix_relative(str(item['path']))} {item['sha256']}"
        for item in sorted(files, key=lambda row: posix_relative(str(row["path"])))
    ]
    return sha256_bytes(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"))


def _git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SnapshotError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout


def inspect_working_tree(repo_root: Path) -> dict[str, Any]:
    """Collect Git HEAD and working-tree status without absolute paths.

    Args:
        repo_root (Path): Git repository root.

    Returns:
        dict[str, Any]: HEAD, dirty flag, and classified relative paths.

    Raises:
        SnapshotError: If Git metadata cannot be read.
    """
    head = _git(repo_root, "rev-parse", "HEAD").strip()
    porcelain = _git(repo_root, "status", "--porcelain", "--untracked-files=all")
    tracked = {
        posix_relative(line)
        for line in _git(repo_root, "ls-files").splitlines()
        if line.strip()
    }
    modified: list[str] = []
    untracked: list[str] = []
    deleted: list[str] = []
    for raw in porcelain.splitlines():
        if not raw:
            continue
        status = raw[:2]
        path = posix_relative(raw[3:] if len(raw) > 3 else raw)
        if " -> " in path:
            path = posix_relative(path.split(" -> ", 1)[1])
        if status == "??":
            untracked.append(path)
        elif "D" in status:
            deleted.append(path)
        else:
            modified.append(path)
    return {
        "git_head": head,
        "working_tree_dirty": bool(porcelain.strip()),
        "modified": sorted(set(modified)),
        "untracked": sorted(set(untracked)),
        "deleted": sorted(set(deleted)),
        "tracked_count": len(tracked),
        "tracked": tracked,
    }


def classify_file_status(relative_path: str, working_tree: Mapping[str, Any]) -> str:
    """Classify a snapshot file as committed, modified, or untracked.

    Args:
        relative_path (str): Snapshot-relative path.
        working_tree (Mapping[str, Any]): ``inspect_working_tree`` result.

    Returns:
        str: ``untracked``, ``modified``, or ``committed``.
    """
    relative = posix_relative(relative_path)
    untracked = set(working_tree.get("untracked") or [])
    modified = set(working_tree.get("modified") or [])
    if relative in untracked:
        return "untracked"
    if relative in modified:
        return "modified"
    return "committed"


def iter_source_files(source_root: Path) -> list[Path]:
    """Return included source files under ``source_root``.

    Args:
        source_root (Path): Tree to inventory.

    Returns:
        list[Path]: Included files in sorted relative-path order.
    """
    included: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(source_root):
        dirnames[:] = sorted(name for name in dirnames if not should_exclude_dir(name))
        current = Path(dirpath)
        for name in sorted(filenames):
            path = current / name
            relative = posix_relative(str(path.relative_to(source_root)))
            if should_include_file(relative):
                included.append(path)
    return included


def inventory_source_tree(
    source_root: Path,
    *,
    working_tree: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build a deterministic file inventory for a source tree.

    Args:
        source_root (Path): Tree to inventory.
        working_tree (Mapping[str, Any] | None): Optional Git status.

    Returns:
        list[dict[str, Any]]: File records with hashes and Git status.
    """
    records: list[dict[str, Any]] = []
    for path in iter_source_files(source_root):
        relative = posix_relative(str(path.relative_to(source_root)))
        payload = path.read_bytes()
        record = {
            "path": relative,
            "sha256": sha256_bytes(payload),
            "size_bytes": len(payload),
        }
        if working_tree is not None:
            record["git_status"] = classify_file_status(relative, working_tree)
        records.append(record)
    return records


def write_deterministic_zip(source_root: Path, files: Iterable[Mapping[str, Any]], dest: Path) -> None:
    """Write a deterministic zip of inventoried files.

    Args:
        source_root (Path): Tree containing the files.
        files (Iterable[Mapping[str, Any]]): Inventory records.
        dest (Path): Destination archive path.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(files, key=lambda row: posix_relative(str(row["path"]))):
            relative = posix_relative(str(item["path"]))
            info = zipfile.ZipInfo(filename=relative, date_time=ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, (source_root / relative).read_bytes())


def _assert_sanitized(payload: Mapping[str, Any]) -> None:
    def _walk(value: Any) -> None:
        if isinstance(value, str):
            if value.startswith("/Users/") or value.startswith("/home/"):
                raise SnapshotError("snapshot manifest contains an absolute home path")
            if "/Users/" in value:
                raise SnapshotError("snapshot manifest contains an absolute home path")
            return
        if isinstance(value, Mapping):
            for item in value.values():
                _walk(item)
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                _walk(item)

    _walk(payload)


def capture_source_snapshot(
    *,
    source_root: Path,
    repo_root: Path,
    snapshot_id: str,
    version: str,
    repository_identity: str,
    manifest_path: Path,
    archive_path: Path,
    provenance: Mapping[str, Any] | None = None,
    captured_at: str | None = None,
    archive_relative_path: str | None = None,
) -> dict[str, Any]:
    """Capture an immutable source snapshot and sanitized manifest.

    Args:
        source_root (Path): Application source tree to archive.
        repo_root (Path): Git repository used for HEAD and dirty status.
        snapshot_id (str): Stable snapshot identifier.
        version (str): Snapshot version such as ``v1``.
        repository_identity (str): Relative repository identity.
        manifest_path (Path): Committed sanitized manifest destination.
        archive_path (Path): Local gitignored archive destination.
        provenance (Mapping[str, Any] | None): Extra sanitized provenance.
        captured_at (str | None): Optional capture timestamp.
        archive_relative_path (str | None): Sanitized private-archive path.

    Returns:
        dict[str, Any]: Written manifest.

    Raises:
        SnapshotError: If the destination exists or verification fails.
    """
    if manifest_path.exists() or archive_path.exists():
        raise SnapshotError(
            f"immutable snapshot already exists for {snapshot_id}; create a new version"
        )
    if not source_root.is_dir():
        raise SnapshotError(f"source root missing: {repository_identity}")
    working_tree = inspect_working_tree(repo_root)
    files = inventory_source_tree(source_root, working_tree=working_tree)
    if not files:
        raise SnapshotError("source snapshot inventory is empty")
    write_deterministic_zip(source_root, files, archive_path)
    archive_sha256 = sha256_file(archive_path)
    timestamp = captured_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    working_tree_public = {
        "git_head": working_tree["git_head"],
        "working_tree_dirty": working_tree["working_tree_dirty"],
        "modified": list(working_tree["modified"]),
        "untracked": list(working_tree["untracked"]),
        "deleted": list(working_tree["deleted"]),
        "included_modified": [
            path for path in working_tree["modified"] if should_include_file(path)
        ],
        "included_untracked": [
            path for path in working_tree["untracked"] if should_include_file(path)
        ],
    }
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "snapshot_id": snapshot_id,
        "version": version,
        "repository_identity": repository_identity,
        "original_git_head": working_tree["git_head"],
        "working_tree": working_tree_public,
        "captured_at": timestamp,
        "inclusion_exclusion_policy": policy_record(),
        "file_count": len(files),
        "files": files,
        "content_tree_sha256": content_tree_hash(files),
        "archive_sha256": archive_sha256,
        "archive_relative_path": archive_relative_path
        or f"datasets/private/source_snapshots/{version}/source.zip",
        "provenance": {
            "source": "local_working_tree",
            "hash_scope": "snapshot_file_bytes",
            "git_head_is_not_sufficient": working_tree["working_tree_dirty"],
            **dict(provenance or {}),
        },
    }
    _assert_sanitized(manifest)
    verify_archive_matches_manifest(archive_path, manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(dump_json(manifest), encoding="utf-8")
    return manifest


def extract_snapshot_archive(archive_path: Path, dest: Path) -> None:
    """Extract a snapshot archive into a local gitignored directory.

    Args:
        archive_path (Path): Private source archive.
        dest (Path): Extraction destination.

    Raises:
        SnapshotError: If the archive is missing.
    """
    if not archive_path.is_file():
        raise SnapshotError(f"snapshot archive missing: {archive_path.name}")
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(dest)


def verify_archive_matches_manifest(archive_path: Path, manifest: Mapping[str, Any]) -> None:
    """Verify archive bytes and members against a snapshot manifest.

    Args:
        archive_path (Path): Private source archive.
        manifest (Mapping[str, Any]): Snapshot manifest.

    Raises:
        SnapshotError: If hashes, membership, or content differ.
    """
    if not archive_path.is_file():
        raise SnapshotError(f"snapshot archive missing: {archive_path.name}")
    actual_archive = sha256_file(archive_path)
    expected_archive = str(manifest.get("archive_sha256") or "")
    if actual_archive != expected_archive:
        raise SnapshotError("snapshot archive SHA-256 does not match manifest")
    expected = {
        posix_relative(str(item["path"])): str(item["sha256"])
        for item in manifest.get("files") or []
    }
    if not expected:
        raise SnapshotError("snapshot manifest has no files")
    with zipfile.ZipFile(archive_path) as archive:
        names = [posix_relative(name) for name in archive.namelist() if not name.endswith("/")]
        if sorted(names) != sorted(expected):
            missing = sorted(set(expected) - set(names))
            extra = sorted(set(names) - set(expected))
            raise SnapshotError(
                f"archive membership mismatch missing={missing} extra={extra}"
            )
        observed: list[dict[str, str]] = []
        for name in names:
            digest = sha256_bytes(archive.read(name))
            if digest != expected[name]:
                raise SnapshotError(f"archive member hash mismatch: {name}")
            observed.append({"path": name, "sha256": digest})
    if content_tree_hash(observed) != manifest.get("content_tree_sha256"):
        raise SnapshotError("archive content-tree hash does not match manifest")


def detect_snapshot_mutation(
    manifest: Mapping[str, Any],
    *,
    archive_path: Path | None = None,
    source_root: Path | None = None,
) -> None:
    """Fail if snapshot bytes no longer match the immutable manifest.

    Args:
        manifest (Mapping[str, Any]): Snapshot manifest.
        archive_path (Path | None): Optional archive to verify.
        source_root (Path | None): Optional extracted or original tree.

    Raises:
        SnapshotError: If mutation or missing files are detected.
    """
    expected = {
        posix_relative(str(item["path"])): str(item["sha256"])
        for item in manifest.get("files") or []
    }
    if archive_path is not None:
        verify_archive_matches_manifest(archive_path, manifest)
    if source_root is None:
        return
    missing = [path for path in expected if not (source_root / path).is_file()]
    if missing:
        raise SnapshotError(f"snapshot source files missing: {missing}")
    observed = []
    for path, digest in expected.items():
        actual = sha256_file(source_root / path)
        if actual != digest:
            raise SnapshotError(f"snapshot mutation detected: {path}")
        observed.append({"path": path, "sha256": actual})
    extra = []
    for file_path in iter_source_files(source_root):
        relative = posix_relative(str(file_path.relative_to(source_root)))
        if relative not in expected:
            extra.append(relative)
    if extra:
        raise SnapshotError(f"snapshot gained unexpected source files: {extra}")
    if content_tree_hash(observed) != manifest.get("content_tree_sha256"):
        raise SnapshotError("source tree content hash does not match manifest")


def resolve_snapshot_path(
    path: str,
    repository: str,
    index: Mapping[str, Any],
) -> str | None:
    """Resolve a Ground Truth path against snapshot-relative inventory keys.

    Args:
        path (str): Ground Truth path, possibly repository-prefixed.
        repository (str): Repository name such as ``shopnova``.
        index (Mapping[str, Any]): Snapshot file index.

    Returns:
        str | None: Matching snapshot-relative path, or None.
    """
    relative = posix_relative(path)
    candidates = [relative]
    stripped = _strip_repo_prefix(relative, repository)
    if stripped not in candidates:
        candidates.append(stripped)
    if repository:
        prefixed = posix_relative(f"{repository}/{stripped}")
        if prefixed not in candidates:
            candidates.append(prefixed)
    for candidate in candidates:
        if candidate in index:
            return candidate
    return None


def snapshot_index(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Index manifest files by relative path.

    Args:
        manifest (Mapping[str, Any]): Snapshot manifest.

    Returns:
        dict[str, dict[str, Any]]: Path to file record.
    """
    return {
        posix_relative(str(item["path"])): dict(item)
        for item in manifest.get("files") or []
    }


def _strip_repo_prefix(path: str, repository: str) -> str:
    relative = posix_relative(path)
    prefix = f"{repository}/"
    if relative.startswith(prefix):
        return relative[len(prefix) :]
    return relative


def _location_name_present(name: str, line: str, text: str) -> bool:
    """Return whether a Ground Truth symbol name is present in source.

    Args:
        name (str): Recorded class, function, or ``Class.method`` name.
        line (str): Cited source line.
        text (str): Full source text.

    Returns:
        bool: True when the recorded name or its class/method parts match.
    """
    if name in line or name in text:
        return True
    if "." not in name:
        return False
    owner, member = name.rsplit(".", 1)
    return bool(owner) and bool(member) and owner in text and (member in line or member in text)


def verify_ground_truth_source_references(
    ground_truth: Mapping[str, Any],
    manifests: Mapping[str, Mapping[str, Any]],
    *,
    source_roots: Mapping[str, Path] | None = None,
) -> list[str]:
    """Reject Ground Truth source references that snapshots cannot verify.

    Args:
        ground_truth (Mapping[str, Any]): Code-dependencies Ground Truth.
        manifests (Mapping[str, Mapping[str, Any]]): Snapshot manifests by repo.
        source_roots (Mapping[str, Path] | None): Optional trees for line checks.

    Returns:
        list[str]: Empty list when every reference verifies.

    Raises:
        SnapshotError: If a reference is missing or hash-mismatched.
    """
    errors: list[str] = []
    indexes = {repo: snapshot_index(manifest) for repo, manifest in manifests.items()}
    for case in ground_truth.get("cases") or []:
        case_id = str(case.get("case_id") or "")
        for ref in case.get("independent_source_references") or []:
            repo = str(ref.get("repository") or "")
            path = str(ref.get("path") or "")
            index = indexes.get(repo, {})
            resolved = resolve_snapshot_path(path, repo, index)
            record = index.get(resolved) if resolved else None
            relative = resolved or posix_relative(path)
            if record is None:
                errors.append(f"{case_id} missing snapshot file {repo}:{relative}")
                continue
            recorded = ref.get("snapshot_sha256")
            if recorded and recorded != record["sha256"]:
                errors.append(f"{case_id} snapshot hash mismatch {repo}:{relative}")
            snapshot_id = ref.get("snapshot_id")
            expected_id = manifests.get(repo, {}).get("snapshot_id")
            if snapshot_id and expected_id and snapshot_id != expected_id:
                errors.append(f"{case_id} snapshot id mismatch {repo}:{relative}")
        if source_roots:
            for loc in case.get("source_locations") or []:
                path = str(loc.get("file") or "")
                repo = str(loc.get("repository") or "")
                if not repo:
                    repo = path.split("/", 1)[0] if "/" in path else ""
                root = source_roots.get(repo)
                if root is None:
                    continue
                index = indexes.get(repo, {})
                resolved = resolve_snapshot_path(path, repo, index) or posix_relative(path)
                file_path = root / resolved
                if not file_path.is_file():
                    stripped = _strip_repo_prefix(path, repo)
                    file_path = root / stripped
                if not file_path.is_file():
                    errors.append(f"{case_id} missing source file {path}")
                    continue
                line_no = int(loc.get("line") or 0)
                lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
                if line_no < 1 or line_no > len(lines):
                    errors.append(f"{case_id} invalid line {path}:{line_no}")
                    continue
                name = str(loc.get("name") or "")
                text = file_path.read_text(encoding="utf-8", errors="replace")
                if name and not _location_name_present(name, lines[line_no - 1], text):
                    errors.append(f"{case_id} name {name} not found in {path}")
    if errors:
        raise SnapshotError("; ".join(errors))
    return errors
