"""Architecture pins for structural conflict / status path (#675)."""

from __future__ import annotations

import ast
from pathlib import Path

from test.architecture.import_scan import imported_roots

REPO_ROOT = Path(__file__).resolve().parents[2]

STRUCTURAL_MODULES = (
    REPO_ROOT / "application" / "project" / "detect_structural_conflicts.py",
    REPO_ROOT / "application" / "project" / "authorized_evidence.py",
    REPO_ROOT / "application" / "project" / "conflict_scope_builder.py",
    REPO_ROOT / "application" / "project" / "context_status.py",
    REPO_ROOT / "application" / "project" / "resolve_conflict_labels.py",
    REPO_ROOT / "domain" / "project" / "conflicts.py",
    REPO_ROOT / "domain" / "project" / "context_outcomes.py",
)

# Reserved for #389 — structural path must not import it.
MODEL_DETECTOR_PREFIX = "application.project.detect_evidence_conflicts"

FORBIDDEN_LAYER_ROOTS = frozenset(
    {
        "infrastructure",
        "composition",
        "presentation",
        "packs",
        "langchain",
        "langgraph",
    }
)

FORBIDDEN_NAMES = frozenset({"ChatModel", "QueryRewriter"})


def _imported_names(path: Path) -> set[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
                names.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.add(node.module.split(".", 1)[0])
            for alias in node.names:
                names.add(alias.name)
    return names


def test_structural_modules_exist() -> None:
    missing = [str(path) for path in STRUCTURAL_MODULES if not path.is_file()]
    assert not missing, missing


def test_structural_path_has_no_chat_model_or_rewriter() -> None:
    for path in STRUCTURAL_MODULES:
        source = path.read_text(encoding="utf-8")
        names = _imported_names(path)
        assert names.isdisjoint(FORBIDDEN_NAMES), (path.name, names & FORBIDDEN_NAMES)
        for token in FORBIDDEN_NAMES:
            assert token not in source, f"{path.name} mentions {token}"


def test_structural_path_avoids_model_detector_module() -> None:
    for path in STRUCTURAL_MODULES:
        source = path.read_text(encoding="utf-8")
        names = _imported_names(path)
        assert MODEL_DETECTOR_PREFIX not in names
        assert MODEL_DETECTOR_PREFIX not in source
        assert "detect_evidence_conflicts" not in source


def test_structural_application_imports_ports_only() -> None:
    for path in STRUCTURAL_MODULES:
        if "application" not in path.parts:
            continue
        roots = imported_roots(path)
        assert roots.isdisjoint(FORBIDDEN_LAYER_ROOTS), (
            path.name,
            sorted(roots & FORBIDDEN_LAYER_ROOTS),
        )


def test_structural_detector_has_no_llm_port_parameters() -> None:
    path = REPO_ROOT / "application" / "project" / "detect_structural_conflicts.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != "detect_structural_conflicts":
            continue
        arg_names = [arg.arg for arg in node.args.args]
        assert arg_names == ["scope"]
        annotations = [
            ast.unparse(arg.annotation)
            for arg in node.args.args
            if arg.annotation is not None
        ]
        joined = " ".join(annotations).lower()
        assert "chat" not in joined
        assert "llm" not in joined
        assert "model" not in joined
        assert "ChatModel" not in source
        return
    raise AssertionError("detect_structural_conflicts not found")
