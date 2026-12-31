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


DOMAIN_SELECTION = REPO_ROOT / "domain" / "project" / "selection_policy.py"
TEAM_ROLE_TOKENS = frozenset(
    {
        "qa",
        "developer",
        "devtools",
        "product_owner",
        "scrum_master",
        "tester_role",
        "engineer_role",
    }
)


def test_answer_is_only_purpose_literal_in_domain_bundle() -> None:
    source = DOMAIN_BUNDLE.read_text(encoding="utf-8")
    assert 'BUILT_IN_PURPOSE_ANSWER = "answer"' in source
    # No pack purpose literals.
    for purpose in ("test_design", "test_generation"):
        assert purpose not in source


def test_answer_is_only_purpose_literal_in_selection_policy_module() -> None:
    source = DOMAIN_SELECTION.read_text(encoding="utf-8")
    assert "BUILT_IN_PURPOSE_ANSWER" in source
    for purpose in ("test_design", "test_generation", "implementation_context"):
        assert purpose not in source


def test_selection_policy_module_has_no_team_role_names() -> None:
    tree = ast.parse(
        DOMAIN_SELECTION.read_text(encoding="utf-8"),
        filename=str(DOMAIN_SELECTION),
    )
    literals = {
        node.value.casefold()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert not (literals & TEAM_ROLE_TOKENS)


_FORBIDDEN_CORE_LITERALS = (
    "technology_profile",
    "architecture_profile",
    "derivedsection",
    "component_type",
)


def test_project_core_has_no_component_type_or_derived_section_literals() -> None:
    roots = (
        REPO_ROOT / "domain" / "project",
        REPO_ROOT / "application" / "project",
    )
    offenders: list[str] = []
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            haystack = path.read_text(encoding="utf-8").casefold()
            for token in _FORBIDDEN_CORE_LITERALS:
                if token in haystack:
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{token}")
    assert offenders == []


def test_pack_selection_policies_have_no_team_role_names() -> None:
    pack_policies = (
        REPO_ROOT
        / "packs"
        / "software_delivery"
        / "project"
        / "selection_policies.py"
    )
    tree = ast.parse(
        pack_policies.read_text(encoding="utf-8"),
        filename=str(pack_policies),
    )
    literals = {
        node.value.casefold()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert not (literals & TEAM_ROLE_TOKENS)
