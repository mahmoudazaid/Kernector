"""Import guard for the #648 work-item create contract modules."""

from __future__ import annotations

from pathlib import Path

import pytest

from test.architecture.import_scan import find_forbidden_imports
from test.architecture.test_layer_boundaries import IO_PACKAGES, LAYER_RULES

REPO_ROOT = Path(__file__).resolve().parents[2]
WORK_ITEMS = REPO_ROOT / "application" / "work_items"

_CREATE_MODULES = sorted(
    [
        *WORK_ITEMS.glob("create_*.py"),
        WORK_ITEMS / "tool_errors.py",
    ]
)

_FORBIDDEN = LAYER_RULES["application"]


def test_create_contract_modules_are_discovered() -> None:
    assert _CREATE_MODULES
    names = {path.name for path in _CREATE_MODULES}
    assert "tool_errors.py" in names
    assert "create_models.py" in names


@pytest.mark.parametrize("module_path", _CREATE_MODULES, ids=lambda p: p.name)
def test_create_contract_modules_forbid_io_and_observability_sdks(
    module_path: Path,
) -> None:
    forbidden = find_forbidden_imports(module_path, _FORBIDDEN)
    assert not forbidden, f"{module_path.name} imports {sorted(forbidden)}"
    assert {"langsmith", "langfuse"} <= IO_PACKAGES


@pytest.mark.parametrize(
    "source",
    [
        "import langsmith\n",
        "from langsmith import Client\n",
        "import langfuse\n",
        "from langfuse import Langfuse\n",
        "import httpx\n",
        "import langchain\n",
    ],
)
def test_planted_create_contract_forbidden_import_is_detected(
    tmp_path: Path, source: str
) -> None:
    module = tmp_path / "planted_create.py"
    module.write_text(source, encoding="utf-8")
    hits = find_forbidden_imports(module, _FORBIDDEN)
    assert hits
    assert hits <= _FORBIDDEN
