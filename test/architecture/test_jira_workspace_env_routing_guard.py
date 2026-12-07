"""#572 seam 1: synthetic fixtures + real-tree workspace Jira env-routing guard."""

from __future__ import annotations

from pathlib import Path

from test.architecture.jira_env_routing_scan import (
    ALLOWLISTED_ENV_ROUTING_ENTRYPOINTS,
    FORBIDDEN_ENV_ROUTING_SYMBOLS,
    PRODUCT_JIRA_ATTRIBUTE_SCAN_GLOBS,
    EnvRoutingHit,
    find_env_routing_reachability,
    find_jira_data_center_attribute_reads,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_ROOT = (
    Path(__file__).resolve().parent / "fixtures" / "jira_env_routing_chain"
)


def test_product_to_wrapper_to_headless_adapter_is_rejected() -> None:
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_entrypoint_modules=frozenset({"headless_adapter"}),
    )

    assert hits == [
        EnvRoutingHit(
            entrypoint="product_entrypoint.py",
            via=("wrapper", "headless_adapter"),
            symbol="headless_adapter",
        )
    ]


def test_product_cannot_inherit_documented_headless_exception_through_wrapper() -> None:
    """Documented headless allowlist applies only when that module is the entrypoint."""
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_entrypoint_modules=frozenset({"headless_adapter"}),
        allowlisted_symbols=frozenset({"headless_adapter", "env_route"}),
    )
    assert hits == [
        EnvRoutingHit(
            entrypoint="product_entrypoint.py",
            via=("wrapper", "headless_adapter"),
            symbol="headless_adapter",
        )
    ]


def test_allowlisted_headless_entrypoint_itself_is_not_reported() -> None:
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "headless_adapter.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_entrypoint_modules=frozenset({"headless_adapter"}),
        allowlisted_symbols=frozenset({"headless_adapter"}),
    )
    assert hits == []


def test_ordinary_settings_and_load_settings_imports_pass() -> None:
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_safe_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_entrypoint_modules=frozenset({"headless_adapter"}),
    )
    assert hits == []


def test_from_package_import_submodule_reaches_headless_adapter() -> None:
    """``from . import headless_adapter`` must count as a module edge, not a symbol."""
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_package_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_entrypoint_modules=frozenset({"headless_adapter"}),
    )
    assert hits == [
        EnvRoutingHit(
            entrypoint="product_package_entrypoint.py",
            via=("headless_adapter",),
            symbol="headless_adapter",
        )
    ]


def test_star_import_from_forbidden_module_is_walked() -> None:
    """``from module import *`` must keep a whole-module edge (not drop the walk)."""
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_star_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_entrypoint_modules=frozenset({"headless_adapter"}),
    )
    assert hits == [
        EnvRoutingHit(
            entrypoint="product_star_entrypoint.py",
            via=("headless_adapter",),
            symbol="headless_adapter",
        )
    ]


def _product_python_files() -> list[Path]:
    files: list[Path] = []
    for pattern in PRODUCT_JIRA_ATTRIBUTE_SCAN_GLOBS:
        files.extend(REPO_ROOT.glob(pattern))
    return sorted({path.resolve() for path in files if path.is_file()})


def test_workspace_aware_product_trees_do_not_read_settings_jira_data_center() -> None:
    """Product routing must not peek at process DC settings (pending-cleanup helpers skipped)."""
    offenders: list[str] = []
    for path in _product_python_files():
        for hit in find_jira_data_center_attribute_reads(
            path,
            skip_function_names=FORBIDDEN_ENV_ROUTING_SYMBOLS,
        ):
            rel = path.relative_to(REPO_ROOT).as_posix()
            offenders.append(f"{rel}:{hit.split(':', 1)[1]}")
    assert offenders == []


def test_workspace_aware_entrypoints_do_not_reach_forbidden_env_routing_symbols() -> None:
    entrypoints = (
        REPO_ROOT / "composition" / "container.py",
        REPO_ROOT / "composition" / "project" / "connectors.py",
        REPO_ROOT / "composition" / "xray_export" / "wiring.py",
        REPO_ROOT / "composition" / "xray_export" / "destination.py",
        REPO_ROOT / "composition" / "jira" / "cloud.py",
        REPO_ROOT / "composition" / "jira" / "edition.py",
        REPO_ROOT / "presentation" / "http" / "deps.py",
        REPO_ROOT / "presentation" / "http" / "routes" / "jira.py",
    )
    offenders: list[str] = []
    for entry in entrypoints:
        for hit in find_env_routing_reachability(
            entry,
            package_root=REPO_ROOT,
            forbidden_modules=frozenset({"composition.jira.data_center"}),
            forbidden_symbols=FORBIDDEN_ENV_ROUTING_SYMBOLS,
            allowlisted_entrypoint_modules=ALLOWLISTED_ENV_ROUTING_ENTRYPOINTS,
        ):
            offenders.append(
                f"{hit.entrypoint}:{hit.symbol}:{'/'.join(hit.via)}"
            )
    assert offenders == []
