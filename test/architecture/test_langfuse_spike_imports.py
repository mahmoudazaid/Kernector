"""Langfuse may appear only under the #680 spike allowlist (source scan)."""

from __future__ import annotations

from pathlib import Path

from test.architecture.import_scan import find_forbidden_imports

REPO_ROOT = Path(__file__).resolve().parents[2]

ALLOWED_LANGFUSE_PREFIXES = (
    "infrastructure/eval/langfuse/",
    "spikes/langfuse_poc/",
)


def _python_files(root: Path) -> list[Path]:
    skip = {".venv", "node_modules", ".git", ".worktrees"}
    files: list[Path] = []
    for path in root.rglob("*.py"):
        if any(part in skip for part in path.parts):
            continue
        files.append(path)
    return files


def test_langfuse_imports_only_in_spike_allowlist() -> None:
    offenders: list[str] = []
    for path in _python_files(REPO_ROOT):
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel.startswith(ALLOWED_LANGFUSE_PREFIXES):
            continue
        if rel.startswith("test/architecture/"):
            continue
        hits = find_forbidden_imports(path, {"langfuse"})
        if hits:
            offenders.append(f"{rel}: {hits}")
    assert offenders == []
