"""Architecture gates for API contract change (ADR 0021).

Ban oasdiff, converter adapters, and spike harness imports from domain and
application. Planted-import tests prove the scanner catches violations.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from test.architecture.import_scan import (
    find_forbidden_imports,
    find_forbidden_module_prefixes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_PREFIXES = {
    "oasdiff",
    "tufin",
    "spec2openapi",
    "openapi_spec_validator",
    "docs.spikes",
    "data.eval.spikes",
    "data.eval.shared",
    "infrastructure.contract_change",
}

PRODUCTION_SCAN_ROOTS = ("domain", "application")


def _py_files(*roots: str) -> list[Path]:
    files: list[Path] = []
    for name in roots:
        root = REPO_ROOT / name
        assert root.is_dir(), f"missing production root {root}"
        files.extend(sorted(root.rglob("*.py")))
    return files


@pytest.mark.parametrize(
    "module_path",
    _py_files(*PRODUCTION_SCAN_ROOTS),
    ids=lambda p: str(p.relative_to(REPO_ROOT)),
)
def test_domain_and_application_forbid_oasdiff_and_spike_imports(
    module_path: Path,
) -> None:
    prefixes = find_forbidden_module_prefixes(module_path, FORBIDDEN_PREFIXES)
    assert not prefixes, f"{module_path}: forbidden prefixes {sorted(prefixes)}"


def test_planted_oasdiff_import_is_detected(tmp_path: Path) -> None:
    module = tmp_path / "bad.py"
    module.write_text("import oasdiff\n", encoding="utf-8")
    assert find_forbidden_imports(module, {"oasdiff"}) == {"oasdiff"}
    assert find_forbidden_module_prefixes(module, FORBIDDEN_PREFIXES)


def test_planted_spike_prefix_is_detected(tmp_path: Path) -> None:
    module = tmp_path / "bad.py"
    module.write_text(
        "from docs.spikes.api_contract_change_735.poc import run\n",
        encoding="utf-8",
    )
    hits = find_forbidden_module_prefixes(module, FORBIDDEN_PREFIXES)
    assert "docs.spikes" in hits


def test_planted_infrastructure_adapter_import_is_detected(tmp_path: Path) -> None:
    module = tmp_path / "bad.py"
    module.write_text(
        "from infrastructure.contract_change.oasdiff_adapter import Adapter\n",
        encoding="utf-8",
    )
    hits = find_forbidden_module_prefixes(module, FORBIDDEN_PREFIXES)
    assert "infrastructure.contract_change" in hits
