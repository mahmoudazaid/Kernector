"""Spike must not be imported from production trees."""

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
    "infrastructure",
)
FORBIDDEN_SNIPPETS = (
    "docs.spikes.735",
    "docs/spikes/735-api-contract-change",
    "735_api_contract_change",
)


def test_production_trees_do_not_reference_735_spike() -> None:
    offenders: list[str] = []
    for name in PRODUCTION_ROOTS:
        root = REPO_ROOT / name
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            rel = path.relative_to(REPO_ROOT)
            for snippet in FORBIDDEN_SNIPPETS:
                # Allow ADR docstring citations of the spike path in contract_change.
                if snippet in text and "adr/0021" not in str(rel):
                    if (
                        "contract_change" in path.parts
                        and snippet.startswith("docs")
                        and "spike" in text.lower()
                    ):
                        continue
                    offenders.append(f"{rel}: {snippet}")
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    if "735" in node.module and "spike" in node.module:
                        offenders.append(f"{rel}: from {node.module}")
    assert offenders == []
