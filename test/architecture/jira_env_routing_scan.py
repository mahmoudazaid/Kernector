"""Transitive import reachability for workspace Jira env-routing guards (#572)."""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from test.architecture.import_scan import _resolve_import_from_module


@dataclass(frozen=True, slots=True)
class EnvRoutingHit:
    """One forbidden env-routing module or symbol reached from an entrypoint."""

    entrypoint: str
    via: tuple[str, ...]
    symbol: str


def find_env_routing_reachability(
    entrypoint: Path,
    *,
    package_root: Path,
    forbidden_modules: frozenset[str],
    forbidden_symbols: frozenset[str] = frozenset(),
    allowlisted_symbols: frozenset[str] = frozenset(),
    allowlisted_entrypoint_modules: frozenset[str] = frozenset(),
) -> list[EnvRoutingHit]:
    """Return hits when *entrypoint* transitively reaches forbidden env routing.

    Follows absolute and relative imports, including ``from X import Y as Z``
    re-exports, ``from package import submodule`` / ``from . import submodule``
    module edges, and ``from module import *`` whole-module edges. Allowlisted
    symbols/modules apply **only** when the scan entrypoint itself is in
    *allowlisted_entrypoint_modules* (documented headless/upgrade/rollback
    entry). A product caller cannot inherit that exception through a wrapper.
    Ordinary ``Settings`` / ``load_settings`` imports never hit unless those
    modules are listed in *forbidden_modules*.
    """
    package_root = package_root.resolve()
    entrypoint = entrypoint.resolve()
    entry_label = entrypoint.relative_to(package_root).as_posix()
    start_name = _module_name_for(entrypoint, package_root)
    entry_is_allowlisted = start_name in allowlisted_entrypoint_modules
    effective_allowlist = allowlisted_symbols if entry_is_allowlisted else frozenset()

    module_index = _index_package_modules(package_root)
    visited: set[str] = set()
    hits: list[EnvRoutingHit] = []

    def walk(module_name: str, path: Path, chain: tuple[str, ...]) -> None:
        if module_name in visited:
            return
        visited.add(module_name)

        if module_name in forbidden_modules:
            # Documented headless entrypoint may scan itself without a hit.
            if entry_is_allowlisted and module_name == start_name and not chain:
                pass
            elif entry_is_allowlisted and module_name in effective_allowlist:
                return
            else:
                hits.append(
                    EnvRoutingHit(
                        entrypoint=entry_label,
                        via=chain if chain else (module_name,),
                        symbol=module_name,
                    )
                )
                return

        for imported_module, imported_symbols in _imports_from(
            path, package_root=package_root, module_index=module_index
        ).items():
            if entry_is_allowlisted and imported_module in effective_allowlist:
                continue
            blocked_syms = [
                sym
                for sym in imported_symbols
                if sym in forbidden_symbols
                and not (entry_is_allowlisted and sym in effective_allowlist)
            ]
            for sym in blocked_syms:
                hits.append(
                    EnvRoutingHit(
                        entrypoint=entry_label,
                        via=(*chain, imported_module),
                        symbol=sym,
                    )
                )
            if (
                entry_is_allowlisted
                and imported_symbols
                and set(imported_symbols) <= effective_allowlist
            ):
                continue
            if blocked_syms and set(imported_symbols) <= (
                forbidden_symbols | effective_allowlist
            ):
                continue
            target_path = module_index.get(imported_module)
            if target_path is None:
                if imported_module in forbidden_modules and not (
                    entry_is_allowlisted
                    and imported_module in effective_allowlist
                ):
                    hits.append(
                        EnvRoutingHit(
                            entrypoint=entry_label,
                            via=(*chain, imported_module),
                            symbol=imported_module,
                        )
                    )
                continue
            walk(imported_module, target_path, (*chain, imported_module))

    walk(start_name, entrypoint, ())
    return hits


def find_jira_data_center_attribute_reads(
    path: Path,
    *,
    skip_function_names: frozenset[str] = frozenset(),
) -> list[str]:
    """Return ``file:line`` for ``*.jira_data_center`` attribute reads.

    ``skip_function_names`` omits bodies of pending-cleanup env-routing helpers
    (still blocked from product entrypoints via import reachability) until the
    cleanup gate deletes them.
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    skip_nodes: set[ast.AST] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in skip_function_names
        ):
            skip_nodes.update(ast.walk(node))
    hits: list[str] = []
    for node in ast.walk(tree):
        if node in skip_nodes:
            continue
        if isinstance(node, ast.Attribute) and node.attr == "jira_data_center":
            hits.append(f"{path.name}:{node.lineno}")
    return hits


# Documented headless / upgrade / rollback modules — only when they are the
# scan entrypoint may their env-routing symbols be allowlisted.
ALLOWLISTED_ENV_ROUTING_ENTRYPOINTS = frozenset(
    {
        "composition.jira.data_center",
        "composition.jira.backfill_workspace_config",
        "composition.jira.env_oauth_migration",
    }
)

FORBIDDEN_ENV_ROUTING_SYMBOLS = frozenset(
    {
        "bound_env_hub_credential_store",
        "_require_env_hub_instance",
        "require_process_bound_jira_when_data_center",
    }
)

# Product trees scanned for ``settings.jira_data_center`` routing leftovers.
PRODUCT_JIRA_ATTRIBUTE_SCAN_GLOBS = (
    "composition/container.py",
    "composition/test_design/**/*.py",
    "composition/xray_export/**/*.py",
    "composition/project/**/*.py",
    "composition/mcp/**/*.py",
    "composition/jira/cloud.py",
    "composition/jira/data_center_hub.py",
    "composition/jira/edition.py",
    "presentation/http/deps.py",
    "presentation/http/routes/jira.py",
    "presentation/http/errors.py",
)


def _index_package_modules(package_root: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for path in package_root.rglob("*.py"):
        if path.name == "__init__.py":
            rel = path.parent.relative_to(package_root)
            name = ".".join(rel.parts) if rel.parts else package_root.name
        else:
            rel = path.relative_to(package_root).with_suffix("")
            name = ".".join(rel.parts)
        if path.parent == package_root and path.name != "__init__.py":
            index[path.stem] = path
        index[name] = path
    return index


def _module_name_for(path: Path, package_root: Path) -> str:
    if path.parent == package_root and path.name != "__init__.py":
        return path.stem
    rel = path.relative_to(package_root)
    if path.name == "__init__.py":
        parts = rel.parent.parts
        return ".".join(parts) if parts else package_root.name
    return ".".join(rel.with_suffix("").parts)


def _imports_from(
    path: Path, *, package_root: Path, module_index: Mapping[str, Path]
) -> dict[str, tuple[str, ...]]:
    """Map imported module → imported names (empty tuple means whole module)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    edges: dict[str, list[str]] = {}

    def _resolve_key(module: str) -> str | None:
        key = module.lstrip(".")
        if not key:
            return None
        if key in module_index:
            return key
        short = key.rsplit(".", 1)[-1]
        if short in module_index:
            return short
        return key

    def add(module: str | None, names: Iterable[str] = ()) -> None:
        if not module:
            return
        key = _resolve_key(module)
        if key is None:
            return
        bucket = edges.setdefault(key, [])
        for name in names:
            if name != "*" and name not in bucket:
                bucket.append(name)

    def _submodule_edge(package: str | None, alias_name: str) -> str | None:
        """Return a module-index key when *alias_name* names a real submodule.

        ``from package import name`` is a module edge only when ``package.name``
        exists, or when ``from . import name`` at the package root resolves to a
        sibling module. Names imported from a plain ``*.py`` module stay symbols.
        """
        if package:
            dotted = f"{package}.{alias_name}"
            if dotted in module_index:
                return dotted
            target = module_index.get(package)
            if target is not None and target.name == "__init__.py":
                child = f"{package}.{alias_name}"
                if child in module_index:
                    return child
                if alias_name in module_index:
                    # Flat package root keyed by stem (fixture packages).
                    child_path = module_index[alias_name]
                    if child_path.parent == target.parent:
                        return alias_name
            return None
        if alias_name in module_index:
            return alias_name
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            absolute = _resolve_relative_within_root(path, node, package_root)
            if absolute is None:
                absolute = _resolve_import_from_module(path, node)
            if absolute is None and node.module:
                absolute = node.module
            remaining: list[str] = []
            for alias in node.names:
                if alias.name == "*":
                    # Whole-module edge — star must still walk the imported module.
                    add(absolute)
                    continue
                submodule = _submodule_edge(absolute, alias.name)
                if submodule is not None:
                    add(submodule)
                else:
                    remaining.append(alias.name)
            if absolute and remaining:
                add(absolute, remaining)
    return {module: tuple(names) for module, names in edges.items()}


def _resolve_relative_within_root(
    path: Path, node: ast.ImportFrom, package_root: Path
) -> str | None:
    """Resolve relative imports against *package_root*, not the whole repo tree."""
    if node.level == 0:
        return node.module
    try:
        rel = path.parent.resolve().relative_to(package_root.resolve())
    except ValueError:
        return None
    parts = list(rel.parts)
    up = node.level - 1
    if up > len(parts):
        return None
    base = parts[: len(parts) - up]
    if node.module:
        return ".".join((*base, *node.module.split("."))) if base else node.module
    return ".".join(base) if base else None
