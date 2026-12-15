"""Architecture boundary: production composition must not import #734 eval."""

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
)
FORBIDDEN_SNIPPETS = (
    "data.eval.spikes.734",
    "data/eval/spikes/734",
    "spike734",
)
# Matches both comma lists and Path / joins: "spikes", "734" and "spikes" / "734".
FORBIDDEN_PATH_RE = re.compile(r"""["']spikes["']\s*[,/]\s*["']734["']""")


def forbidden_contracts_import(tree: ast.AST) -> str | None:
    """Reject any level-0 import of ``contracts`` / ``contracts.*`` (incl. nested)."""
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


def forbidden_spike_path_segment(text: str) -> bool:
    """True when source embeds a spikes/734 path segment join or list."""
    return FORBIDDEN_PATH_RE.search(text) is not None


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
            if forbidden_spike_path_segment(text):
                offenders.append(f"{rel}: path-segment spikes/734")
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                continue
            hit = forbidden_contracts_import(tree)
            if hit:
                offenders.append(f"{rel}: {hit}")
    assert offenders == []


def test_detects_function_local_contracts_import() -> None:
    tree = ast.parse(
        "def _m():\n"
        "    from contracts.ground_truth import validate_ground_truth\n"
    )
    assert forbidden_contracts_import(tree) is not None


def test_detects_type_checking_contracts_import() -> None:
    tree = ast.parse(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from contracts.cases import ImpactCase\n"
    )
    assert forbidden_contracts_import(tree) is not None


def test_detects_try_except_contracts_import() -> None:
    tree = ast.parse(
        "try:\n"
        "    import contracts.leakage\n"
        "except ImportError:\n"
        "    pass\n"
    )
    assert forbidden_contracts_import(tree) is not None


def test_detects_slash_joined_spike_path_segments() -> None:
    text = (
        'sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '
        '"data" / "eval" / "spikes" / "734"))'
    )
    assert forbidden_spike_path_segment(text) is True


def test_config_a_runner_prediction_path_does_not_import_gt() -> None:
    """Thread 16: prediction path must not load ground_truth / offline_scorer."""
    import os
    import subprocess
    import sys

    spike_docs = REPO_ROOT / "docs" / "spikes" / "734-planning-time-change-impact"
    harness = REPO_ROOT / "data" / "eval" / "spikes" / "734"
    script = (
        "import sys\n"
        f"sys.path[:0] = {[str(REPO_ROOT), str(harness), str(spike_docs)]!r}\n"
        "import poc.runner\n"
        "import poc.impact_reasoner\n"
        "forbidden = {'contracts.ground_truth', 'contracts.offline_scorer'}\n"
        "loaded = forbidden.intersection(sys.modules)\n"
        "assert not loaded, loaded\n"
        "print('ok')\n"
    )
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "ok" in proc.stdout
