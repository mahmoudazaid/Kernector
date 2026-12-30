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


def _collect_offenders(root: Path, *, relative_to: Path | None = None) -> list[str]:
    offenders: list[str] = []
    if not root.is_dir():
        return offenders
    base = relative_to or root
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            rel = str(path.relative_to(base))
        except ValueError:
            rel = str(path)
        for snippet in FORBIDDEN_SNIPPETS:
            if snippet in text:
                offenders.append(f"{rel}: {snippet}")
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if "735" in node.module and "spike" in node.module:
                    offenders.append(f"{rel}: from {node.module}")
    return offenders


def test_production_trees_do_not_reference_735_spike() -> None:
    offenders: list[str] = []
    for name in PRODUCTION_ROOTS:
        offenders.extend(
            _collect_offenders(REPO_ROOT / name, relative_to=REPO_ROOT)
        )
    assert offenders == []


def test_planted_spike_path_reference_is_detected(tmp_path: Path) -> None:
    """Regression: string path refs under contract_change must not be exempt."""
    planted = (
        tmp_path
        / "infrastructure"
        / "contract_change"
        / "oasdiff_adapter.py"
    )
    planted.parent.mkdir(parents=True)
    planted.write_text(
        'import runpy\n'
        'runpy.run_path("docs/spikes/735-api-contract-change/poc/run_poc.py")\n',
        encoding="utf-8",
    )
    offenders = _collect_offenders(
        tmp_path / "infrastructure", relative_to=tmp_path
    )
    assert any("docs/spikes/735-api-contract-change" in item for item in offenders)
