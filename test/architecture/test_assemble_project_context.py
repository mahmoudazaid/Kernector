"""Architecture pins for AssembleProjectContext (#673 / ADR 0011)."""

from __future__ import annotations

import ast
from pathlib import Path

from test.architecture.import_scan import imported_roots

REPO_ROOT = Path(__file__).resolve().parents[2]
ASSEMBLE = REPO_ROOT / "application" / "project" / "assemble_context.py"
DOMAIN_BUNDLE = REPO_ROOT / "domain" / "project" / "context_bundle.py"


def test_assembler_has_no_chat_model_dependency() -> None:
    source = ASSEMBLE.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(ASSEMBLE))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".", 1)[0])
            imported.update(alias.name for alias in node.names)
    assert "ChatModel" not in imported
    assert "QueryRewriter" not in imported
    assert "ChatModel" not in source
    assert "QueryRewriter" not in source


def test_assembler_application_imports_ports_only() -> None:
    roots = imported_roots(ASSEMBLE)
    forbidden = {
        "infrastructure",
        "composition",
        "presentation",
        "packs",
        "langchain",
        "langgraph",
    }
    assert roots.isdisjoint(forbidden), sorted(roots & forbidden)


def test_answer_is_only_purpose_literal_in_domain_bundle() -> None:
    source = DOMAIN_BUNDLE.read_text(encoding="utf-8")
    assert 'BUILT_IN_PURPOSE_ANSWER = "answer"' in source
    # No pack purpose literals.
    for purpose in ("test_design", "test_generation"):
        assert purpose not in source
