"""Architecture pins for application/citations (ADR 0020 / ADR 0008)."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

from test.architecture.import_scan import (
    find_forbidden_imports,
    find_forbidden_module_prefixes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CITATIONS_ROOT = REPO_ROOT / "application" / "citations"
DOMAIN_CITATIONS_ROOT = REPO_ROOT / "domain" / "citations"

# Layers scanned for parallel CitationResolver ports / resolve(self, citation)
# implementations (ADR 0020 D1). Sole allowed concrete path: composition/citations/resolver.py.
_RESOLVER_SCAN_ROOTS = (
    REPO_ROOT / "presentation",
    REPO_ROOT / "composition",
    REPO_ROOT / "infrastructure",
    REPO_ROOT / "packs",
)
_RESOLVER_ALLOWED_RELATIVE = Path("composition") / "citations" / "resolver.py"

FORBIDDEN_ROOTS = frozenset(
    {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
        "langchain",
        "langgraph",
        "openai",
        "anthropic",
        "google",
        "fastapi",
        "starlette",
    }
)

FORBIDDEN_PREFIXES = frozenset(
    {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
    }
)

# Submodules that must not import application.contracts at runtime.
# resolver.py may reference Citation under TYPE_CHECKING only (ADR 0020 D1).
NO_RUNTIME_CONTRACTS_MODULES = frozenset(
    {
        "location.py",
        "navigation.py",
        "parent.py",
        "resolver.py",
        "__init__.py",
    }
)


def _citation_modules() -> list[Path]:
    return sorted(CITATIONS_ROOT.rglob("*.py"))


def _runtime_module_prefixes(path: Path) -> set[str]:
    """Return absolute import module names outside ``if TYPE_CHECKING`` blocks."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    type_checking_nodes: set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            test = node.test
            if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
                for child in ast.walk(node):
                    type_checking_nodes.add(child)

    hits: set[str] = set()
    for node in ast.walk(tree):
        if node in type_checking_nodes:
            continue
        if isinstance(node, ast.Import):
            hits.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            hits.add(node.module)
            for alias in node.names:
                if alias.name != "*":
                    hits.add(f"{node.module}.{alias.name}")
    return hits


def test_citations_package_forbids_outer_layer_imports() -> None:
    violations: list[str] = []
    for path in _citation_modules():
        roots = find_forbidden_imports(path, set(FORBIDDEN_ROOTS))
        prefixes = find_forbidden_module_prefixes(path, set(FORBIDDEN_PREFIXES))
        if roots or prefixes:
            rel = path.relative_to(REPO_ROOT)
            violations.append(
                f"{rel}: roots={sorted(roots)} prefixes={sorted(prefixes)}"
            )
    assert not violations, "\n".join(violations)


def test_citations_submodules_avoid_runtime_contracts_import() -> None:
    """Cycle-sensitive modules must not import contracts at runtime."""
    violations: list[str] = []
    for path in _citation_modules():
        if path.name not in NO_RUNTIME_CONTRACTS_MODULES:
            continue
        runtime = _runtime_module_prefixes(path)
        if any(
            name == "application.contracts"
            or name.startswith("application.contracts.")
            for name in runtime
        ):
            violations.append(str(path.relative_to(REPO_ROOT)))
    assert not violations, (
        "runtime contracts import in cycle-sensitive modules: "
        + ", ".join(violations)
    )


def test_no_grandfathered_citations_root_module() -> None:
    assert not (REPO_ROOT / "application" / "citations.py").exists()
    assert (CITATIONS_ROOT / "__init__.py").is_file()
    assert (CITATIONS_ROOT / "build.py").is_file()
    from test.architecture.test_layer_grouping import (
        GRANDFATHERED_ROOT_MODULES,
    )

    assert "citations" not in GRANDFATHERED_ROOT_MODULES["application"]


def _resolver_shape_hits(path: Path) -> list[str]:
    """Flag classes named *CitationResolver* or defining resolve(self, citation, ...)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        rel = f"{path.relative_to(REPO_ROOT)}:{node.lineno}"
        if "CitationResolver" in node.name:
            hits.append(f"{rel} class {node.name}")
            continue
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if item.name != "resolve" or len(item.args.args) < 2:
                continue
            second = item.args.args[1].arg
            if second == "citation":
                hits.append(f"{rel} class {node.name}.resolve(self, citation, ...)")
                break
    return hits


def test_citation_resolver_not_redefined_outside_port() -> None:
    """ADR 0020 D1: only composition/citations/resolver.py may implement the port.

    Scan presentation/, composition/, infrastructure/, and packs/ for any class
    whose name contains CitationResolver or that defines resolve(self, citation).
    """
    violations: list[str] = []
    for root in _RESOLVER_SCAN_ROOTS:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(REPO_ROOT)
            if rel == _RESOLVER_ALLOWED_RELATIVE:
                continue
            violations.extend(_resolver_shape_hits(path))
    assert not violations, (
        "CitationResolver shape outside sole allowed composition path "
        f"({_RESOLVER_ALLOWED_RELATIVE}):\n"
        + "\n".join(violations)
    )


def test_citations_package_transitive_imports_stay_inner() -> None:
    """ADR 0020: importing citation submodules must not pull outer layers."""
    code = r"""
import sys

import application.citations.location  # noqa: F401
import application.citations.navigation  # noqa: F401
import application.citations.parent  # noqa: F401
import application.citations.resolver  # noqa: F401
import application.citations.build  # noqa: F401
import application.citations.disclosure  # noqa: F401
import application.citations.url_policy  # noqa: F401

forbidden = (
    "infrastructure",
    "presentation",
    "composition",
    "packs",
    "langchain",
    "langgraph",
    "openai",
    "anthropic",
    "fastapi",
    "starlette",
)
hits = [
    name
    for name in sys.modules
    if name in forbidden or any(name.startswith(p + ".") for p in forbidden)
]
assert not hits, hits
print("ok", flush=True)
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout


def test_domain_citations_package_exists() -> None:
    """ADR 0020 D3: closed locations + LocationProvenance live in domain."""
    assert (DOMAIN_CITATIONS_ROOT / "__init__.py").is_file()
    assert (DOMAIN_CITATIONS_ROOT / "location.py").is_file()
    assert (DOMAIN_CITATIONS_ROOT / "ports.py").is_file()
    assert (DOMAIN_CITATIONS_ROOT / "provenance.py").is_file()


_PROVENANCE_FORBIDDEN_ROOTS = frozenset(
    {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
        "langchain",
        "langgraph",
        "openai",
        "anthropic",
        "google",
        "fastapi",
        "starlette",
    }
)

_PROVENANCE_FORBIDDEN_PREFIXES = frozenset(
    {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
        "langchain",
        "langgraph",
        "openai",
        "anthropic",
        "application",
    }
)


def test_provenance_modules_forbid_ai_provider_pack_framework_imports() -> None:
    """#698: domain provenance + ports stay free of LLM/provider/pack/framework."""
    paths = (
        DOMAIN_CITATIONS_ROOT / "provenance.py",
        DOMAIN_CITATIONS_ROOT / "ports.py",
        DOMAIN_CITATIONS_ROOT / "location.py",
    )
    violations: list[str] = []
    for path in paths:
        roots = find_forbidden_imports(path, set(_PROVENANCE_FORBIDDEN_ROOTS))
        prefixes = find_forbidden_module_prefixes(
            path, set(_PROVENANCE_FORBIDDEN_PREFIXES)
        )
        if roots or prefixes:
            rel = path.relative_to(REPO_ROOT)
            violations.append(
                f"{rel}: roots={sorted(roots)} prefixes={sorted(prefixes)}"
            )
    assert not violations, "\n".join(violations)


def test_application_location_reexports_domain_types() -> None:
    """application.citations.location must re-export domain type identity."""
    from application.citations import location as app_loc
    from domain.citations import location as domain_loc

    for name in (
        "PageLocation",
        "ParagraphLocation",
        "CellRangeLocation",
        "SlideLocation",
        "LineRangeLocation",
        "SectionLocation",
        "AnchorLocation",
        "is_evidence_location",
    ):
        assert getattr(app_loc, name) is getattr(domain_loc, name), name


def test_infrastructure_may_import_domain_citation_locations() -> None:
    """Layer gates: infrastructure can use domain locations, not application."""
    code = r"""
from domain.citations.location import PageLocation, require_evidence_location
from domain.citations.ports import LocationProvenance
from domain.errors import DomainValidationError

loc = PageLocation(page=1)
assert require_evidence_location(loc) is loc
try:
    PageLocation(page=0)
except DomainValidationError:
    pass
else:
    raise AssertionError("expected DomainValidationError")

assert LocationProvenance is not None
print("ok", flush=True)
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout


def test_domain_citations_forbid_application_imports() -> None:
    """domain/citations must not import application (layer gate)."""
    violations: list[str] = []
    for path in sorted(DOMAIN_CITATIONS_ROOT.rglob("*.py")):
        runtime = _runtime_module_prefixes(path)
        if any(
            name == "application" or name.startswith("application.")
            for name in runtime
        ):
            violations.append(str(path.relative_to(REPO_ROOT)))
    assert not violations, (
        "application import in domain/citations: " + ", ".join(violations)
    )


_URL_POLICY_ALLOWED_RELATIVE = Path("composition") / "citations" / "url_policy.py"
_COMPOSITION_CITATIONS_ROOT = REPO_ROOT / "composition" / "citations"
_URL_POLICY_SCAN_ROOTS = (
    REPO_ROOT / "application",
    REPO_ROOT / "presentation",
    REPO_ROOT / "infrastructure",
    REPO_ROOT / "packs",
    REPO_ROOT / "composition",
)


def _url_policy_shape_hits(path: Path) -> list[str]:
    """Flag *CitationUrlPolicy* classes or evaluate(..., trusted_origins=...)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        rel = f"{path.relative_to(REPO_ROOT)}:{node.lineno}"
        if "CitationUrlPolicy" in node.name:
            hits.append(f"{rel} class {node.name}")
            continue
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if item.name != "evaluate":
                continue
            kwonly = {arg.arg for arg in item.args.kwonlyargs}
            if "trusted_origins" in kwonly:
                hits.append(
                    f"{rel} class {node.name}.evaluate(..., trusted_origins=...)"
                )
                break
            for arg in item.args.args:
                if arg.arg == "trusted_origins":
                    hits.append(
                        f"{rel} class {node.name}.evaluate(..., trusted_origins)"
                    )
                    break
    return hits


def test_citation_url_policy_concrete_only_under_composition() -> None:
    """ADR 0020 D4 / #697: sole CitationUrlPolicy impl under composition/citations/."""
    violations: list[str] = []
    for root in _URL_POLICY_SCAN_ROOTS:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(REPO_ROOT)
            if rel == _URL_POLICY_ALLOWED_RELATIVE:
                continue
            # Port Protocol lives in application/citations/url_policy.py.
            if rel == Path("application") / "citations" / "url_policy.py":
                continue
            violations.extend(_url_policy_shape_hits(path))
    assert not violations, (
        "CitationUrlPolicy shape outside sole allowed composition path "
        f"({_URL_POLICY_ALLOWED_RELATIVE}):\n" + "\n".join(violations)
    )
    assert (_COMPOSITION_CITATIONS_ROOT / "url_policy.py").is_file()
    assert (_COMPOSITION_CITATIONS_ROOT / "origins.py").is_file()
    assert (CITATIONS_ROOT / "url_policy.py").is_file()
    assert (CITATIONS_ROOT / "disclosure.py").is_file()


def test_citation_disclosure_dual_gate_uses_access_and_authz_ports() -> None:
    """#697 AC 8: disclosure authorizes via ProjectAccessPolicy + AuthorizationPolicy."""
    path = CITATIONS_ROOT / "disclosure.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imported.add(alias.name)
    assert "ProjectAccessPolicy" in imported, (
        "disclosure must import ProjectAccessPolicy"
    )
    assert "AuthorizationPolicy" in imported, (
        "disclosure must import AuthorizationPolicy"
    )
    assert "can_read" in source
    assert 'authz_policy.allows' in source or "authz_policy.allows(" in source
    assert "project.read" in source
    # No parallel composition helper import for the dual-gate.
    roots = find_forbidden_imports(path, {"composition"})
    prefixes = find_forbidden_module_prefixes(path, {"composition"})
    assert not roots and not prefixes, f"disclosure: {roots=} {prefixes=}"


def test_disclosure_and_url_policy_ports_forbid_composition_import() -> None:
    """application/citations disclosure + url_policy ports stay composition-free."""
    for name in ("disclosure.py", "url_policy.py"):
        path = CITATIONS_ROOT / name
        roots = find_forbidden_imports(path, {"composition"})
        prefixes = find_forbidden_module_prefixes(path, {"composition"})
        assert not roots and not prefixes, f"{name}: {roots=} {prefixes=}"


def test_citations_disclosure_transitive_import_stays_inner() -> None:
    """Importing disclosure/url_policy ports must not pull composition."""
    code = r"""
import sys

import application.citations.disclosure  # noqa: F401
import application.citations.url_policy  # noqa: F401

forbidden = ("composition", "infrastructure", "presentation", "packs")
hits = [
    name
    for name in sys.modules
    if name in forbidden or any(name.startswith(p + ".") for p in forbidden)
]
assert not hits, hits
print("ok", flush=True)
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout
