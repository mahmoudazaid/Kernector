"""Transitive import reachability for workspace Jira env-routing guards (#572)."""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping, Sequence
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
    allowlisted_symbols: frozenset[str] = frozenset(),
) -> list[EnvRoutingHit]:
    """Return hits when *entrypoint* transitively reaches a forbidden module.

    Follows absolute and relative imports, including ``from X import Y as Z``
    re-exports. ``allowlisted_symbols`` skips named env-routing symbols that
    remain for documented headless/upgrade/rollback flows; ordinary imports of
    shared config modules that are not in *forbidden_modules* never hit.
    """
    package_root = package_root.resolve()
    entrypoint = entrypoint.resolve()
    entry_label = entrypoint.relative_to(package_root).as_posix()

    module_index = _index_package_modules(package_root)
    visited: set[str] = set()
    hits: list[EnvRoutingHit] = []

    def walk(module_name: str, path: Path, chain: tuple[str, ...]) -> None:
        if module_name in visited:
            return
        visited.add(module_name)

        if module_name in forbidden_modules:
            if module_name not in allowlisted_symbols:
                hits.append(
                    EnvRoutingHit(
                        entrypoint=entry_label,
                        via=chain,
                        symbol=module_name,
                    )
                )
            return

        for imported_module, imported_symbols in _imports_from(
            path, package_root=package_root, module_index=module_index
        ).items():
            if imported_module in allowlisted_symbols:
                continue
            if (
                imported_symbols
                and set(imported_symbols) <= allowlisted_symbols
            ):
                continue
            target_path = module_index.get(imported_module)
            if target_path is None:
                if (
                    imported_module in forbidden_modules
                    and imported_module not in allowlisted_symbols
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

    start_name = _module_name_for(entrypoint, package_root)
    walk(start_name, entrypoint, ())
    return hits

def _index_package_modules(package_root: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for path in package_root.rglob("*.py"):
        if path.name == "__init__.py":
            rel = path.parent.relative_to(package_root)
            name = ".".join(rel.parts) if rel.parts else package_root.name
        else:
            rel = path.relative_to(package_root).with_suffix("")
            name = ".".join(rel.parts)
        # Fixture packages are scanned as a flat root: prefer basename keys for
        # top-level modules so relative imports resolve as ``wrapper``.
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

    def add(module: str | None, names: Iterable[str] = ()) -> None:
        if not module:
            return
        key = module.lstrip(".")
        if not key:
            return
        # Prefer the shortest indexed key so flat fixture modules match.
        if key not in module_index:
            short = key.rsplit(".", 1)[-1]
            if short in module_index:
                key = short
        bucket = edges.setdefault(key, [])
        for name in names:
            if name != "*" and name not in bucket:
                bucket.append(name)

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
            names = tuple(alias.name for alias in node.names)
            add(absolute, names)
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
