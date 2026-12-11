"""The lifecycle serves any entry point without transport knowledge (ADR 0019 §1)."""

from __future__ import annotations

import ast
import uuid
from pathlib import Path

from application.progress.lifecycle import OperationLifecycle
from application.progress.reporting import report_stage
from domain.progress import OperationOwner, OperationStatus
from infrastructure.progress.memory_store import InMemoryOperationProgressStore

REPO_ROOT = Path(__file__).resolve().parents[3]
_TRANSPORT_ROOTS = {"fastapi", "starlette", "uvicorn", "mcp", "httpx", "requests", "presentation"}


def test_generated_id_entry_point_uses_same_lifecycle(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    """An MCP/CLI-style caller generates its own id and reuses ``track`` unchanged."""
    owner = OperationOwner(workspace_id="ws_mcp", principal_id="usr_operator")
    generated = str(uuid.uuid4())
    with lifecycle.track(owner, kind="connector_sync", operation_id=generated, subject="jira"):
        report_stage("listing")
    snapshot = store.get("ws_mcp", generated)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.SUCCEEDED
    assert snapshot.stage == "listing"


def test_progress_packages_import_no_transport_and_omit_header_name() -> None:
    for package in ("domain/progress", "application/progress"):
        for module in sorted((REPO_ROOT / package).rglob("*.py")):
            source = module.read_text(encoding="utf-8")
            assert "X-Kernector-Operation-Id" not in source, module
            assert "x-kernector-operation-id" not in source.lower(), module
            tree = ast.parse(source)
            for node in ast.walk(tree):
                roots: set[str] = set()
                if isinstance(node, ast.Import):
                    roots = {alias.name.split(".")[0] for alias in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    roots = {node.module.split(".")[0]}
                assert not roots & _TRANSPORT_ROOTS, (module, roots)
