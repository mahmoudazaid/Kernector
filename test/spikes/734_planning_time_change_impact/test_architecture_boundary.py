"""Architecture boundary: production composition must not import #734 eval."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCTION_ROOTS = (
    "application",
    "composition",
    "presentation",
    "domain",
    "packs",
)
FORBIDDEN_SNIPPETS = (
    "data.eval.spikes.734",
    "data/eval/spikes/734",
    "spike734",
)
FORBIDDEN_PATH_SEGMENTS = ('"spikes", "734"', "'spikes', '734'")


def _forbidden_contracts_import(tree: ast.AST) -> str | None:
    """Reject top-level (level 0) imports of ``contracts`` / ``contracts.*``."""
    for node in tree.body if isinstance(tree, ast.Module) else []:
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name == "contracts" or name.startswith("contracts."):
                    return f"import {name}"
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue
            mod = node.module or ""
            if mod == "contracts" or mod.startswith("contracts."):
                return f"from {mod} import ..."
    return None


def test_production_trees_do_not_reference_734_eval_harness() -> None:
    offenders: list[str] = []
    for name in PRODUCTION_ROOTS:
        root = REPO_ROOT / name
        assert root.is_dir(), f"expected production root missing: {root}"
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            rel = path.relative_to(REPO_ROOT)
            for snippet in FORBIDDEN_SNIPPETS:
                if snippet in text:
                    offenders.append(f"{rel}: {snippet}")
            for segment in FORBIDDEN_PATH_SEGMENTS:
                if segment in text:
                    offenders.append(f"{rel}: path-segment {segment}")
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                continue
            hit = _forbidden_contracts_import(tree)
            if hit:
                offenders.append(f"{rel}: {hit}")
    assert offenders == []
