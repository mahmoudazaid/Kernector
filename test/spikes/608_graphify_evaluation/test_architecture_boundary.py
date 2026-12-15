"""Seam 5: production trees must not import #608 spike Graphify modules."""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCTION_ROOTS = (
    "application",
    "composition",
    "presentation",
    "domain",
    "packs",
    "infrastructure",
)
FORBIDDEN_SNIPPETS = (
    "data.eval.spikes.608",
    "data/eval/spikes/608",
    "spike608",
    "graphifyy",
    "Graphify-Labs",
)
FORBIDDEN_PATH_RE = re.compile(r"""["']spikes["']\s*[,/]\s*["']608["']""")


def forbidden_contracts_import(tree: ast.AST) -> str | None:
    for node in ast.walk(tree):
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


def test_production_trees_do_not_reference_608_eval_harness() -> None:
    offenders: list[str] = []
    for name in PRODUCTION_ROOTS:
        root = REPO_ROOT / name
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            rel = path.relative_to(REPO_ROOT)
            for snippet in FORBIDDEN_SNIPPETS:
                if snippet in text:
                    offenders.append(f"{rel}: {snippet}")
            if FORBIDDEN_PATH_RE.search(text):
                offenders.append(f"{rel}: path-segment spikes/608")
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                continue
            hit = forbidden_contracts_import(tree)
            if hit:
                # infrastructure may import many things; only flag level-0 contracts
                # if it's clearly the eval harness — skip generic false positives by
                # requiring 608 snippet co-occurrence.
                if "608" in text or "spike" in text.lower():
                    offenders.append(f"{rel}: {hit}")
    assert offenders == []


def test_spike_poc_must_not_live_under_connectors() -> None:
    connectors = REPO_ROOT / "infrastructure" / "connectors"
    if not connectors.is_dir():
        return
    offenders = [
        str(p.relative_to(REPO_ROOT))
        for p in connectors.rglob("*")
        if "graphify" in p.name.lower()
    ]
    assert offenders == []
