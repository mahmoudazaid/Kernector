"""Verify code-dependency claims against repository source files.

Graphify-reported relationships are candidates only. Confirmed evaluation
claims require independently readable source evidence.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from poc.relationship_registry import canonicalize_relationship, relationship_supported

_REPO_ROOT = Path(__file__).resolve().parents[4]
_SNAPSHOT_ROOT = _REPO_ROOT / "data" / "eval" / "datasets"
DEFAULT_SOURCE_ROOTS = {
    "shopnova": Path(
        os.environ.get(
            "SHOPNOVA_SOURCE_ROOT",
            str(_SNAPSHOT_ROOT / "shopnova" / "source_snapshots" / "v1" / "tree"),
        )
    ),
    "erpnext": Path(
        os.environ.get(
            "ERPNEXT_SOURCE_ROOT",
            str(_SNAPSHOT_ROOT / "erpnext" / "source_snapshots" / "v1" / "tree"),
        )
    ),
    "frappe": Path(
        os.environ.get(
            "FRAPPE_SOURCE_ROOT",
            str(_SNAPSHOT_ROOT / "frappe" / "source_snapshots" / "v1" / "tree"),
        )
    ),
}

_REPO_PREFIXES = ("shopnova", "erpnext", "frappe")


def repository_for_path(path: str) -> str:
    """Infer repository identity from a repository-relative path.

    Args:
        path (str): Repository-relative source path.

    Returns:
        str: Repository id, or empty when unknown.
    """
    text = path.replace("\\", "/").lstrip("./")
    for repo in _REPO_PREFIXES:
        if text == repo or text.startswith(f"{repo}/"):
            return repo
    return ""


def resolve_source_file(
    relative_path: str,
    *,
    repository: str = "",
    roots: Mapping[str, Path] | None = None,
) -> Path | None:
    """Resolve a repository-relative path against local source roots.

    Args:
        relative_path (str): Path recorded on the evidence record.
        repository (str): Optional repository id.
        roots (Mapping[str, Path] | None): Override source roots.

    Returns:
        Path | None: Existing file path, or None when unresolved.
    """
    text = relative_path.replace("\\", "/").lstrip("./")
    repo = repository or repository_for_path(text)
    search_roots = dict(roots or DEFAULT_SOURCE_ROOTS)
    candidates: list[Path] = []
    if repo and repo in search_roots:
        root = search_roots[repo]
        candidates.append(root / text)
        if text.startswith(f"{repo}/"):
            candidates.append(root / text[len(repo) + 1 :])
        candidates.append(root / repo / text)
    for root in search_roots.values():
        candidates.append(root / text)
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved
    return None


def read_source_line(path: Path, line_number: int) -> str | None:
    """Return one 1-indexed source line, or None when out of range.

    Args:
        path (Path): Source file.
        line_number (int): 1-indexed line number.

    Returns:
        str | None: Line text without the trailing newline.
    """
    if line_number < 1:
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    if line_number > len(lines):
        return None
    return lines[line_number - 1]


def _line_supports_relationship(line: str, relationship: str, target_file: str) -> bool:
    text = line.lower()
    canonical = canonicalize_relationship(relationship)
    target_name = Path(target_file.replace("\\", "/")).name.lower()
    stem = Path(target_file.replace("\\", "/")).stem.lower()
    if relationship in {"doctype_list_js", "doctype_js", "app_include_js", "app_include_css"}:
        return target_name in text or stem in text or relationship in text
    if canonical == "registers_hook":
        return any(
            token in text
            for token in (
                "doctype_js",
                "doctype_list_js",
                "app_include_js",
                "app_include_css",
                "after_install",
                "after_migrate",
                target_name,
            )
        )
    if relationship == "whitelisted_method" or (
        canonical == "invokes_api" and "whitelist" in text
    ):
        return "whitelist" in text or "def " in text
    if relationship == "js_to_python_api" or canonical == "invokes_api":
        return "frappe.call" in text or "method" in text or stem in text
    if canonical == "cross_repository_dependency":
        return "listview_settings" in text or "stock reservation" in text or stem in text
    if canonical == "imports":
        return "import" in text or "from " in text
    if canonical == "calls":
        return stem in text or "(" in text
    return bool(text.strip())


def verify_relationship_against_source(
    record: dict[str, Any],
    *,
    roots: Mapping[str, Path] | None = None,
) -> dict[str, Any]:
    """Confirm a typed relationship from repository source, not Graphify alone.

    Args:
        record (dict[str, Any]): Candidate code-dependency evidence.
        roots (Mapping[str, Path] | None): Optional source-root override.

    Returns:
        dict[str, Any]: Verification result with ``confirmed`` and reasons.
    """
    errors: list[str] = []
    source_file = str(record.get("source_file") or record.get("file") or "")
    target_file = str(record.get("target_file") or source_file)
    relationship = str(record.get("relationship") or "")
    repository = str(record.get("repository") or repository_for_path(source_file))
    if not source_file:
        errors.append("missing source provenance")
    if relationship and not relationship_supported(relationship):
        errors.append("unsupported relationship type")
    source_path = resolve_source_file(source_file, repository=repository, roots=roots)
    target_repo = repository_for_path(target_file) or repository
    target_path = resolve_source_file(target_file, repository=target_repo, roots=roots)
    if source_file and source_path is None:
        errors.append("source file is not independently readable")
    if target_file and target_path is None:
        errors.append("target file is not independently readable")
    source_line = record.get("source_line_start") or record.get("source_line")
    line_text = None
    if source_path is not None and source_line:
        try:
            line_no = int(source_line)
        except (TypeError, ValueError):
            errors.append("source line range is invalid")
            line_no = 0
        if line_no:
            line_text = read_source_line(source_path, line_no)
            if line_text is None:
                errors.append("source line range is outside the file")
            elif relationship and not _line_supports_relationship(
                line_text, relationship, target_file
            ):
                errors.append("source line does not support the reported relationship")
    confirmed = not errors and source_path is not None
    return {
        "confirmed": confirmed,
        "verification_status": "confirmed" if confirmed else "unverified",
        "errors": errors,
        "source_path": str(source_path) if source_path else "",
        "target_path": str(target_path) if target_path else "",
        "source_line_text": line_text,
        "graphify_report_alone": False,
    }
