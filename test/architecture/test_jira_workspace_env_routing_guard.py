"""#572: workspace-aware Jira paths must not reach env/headless routing."""

from __future__ import annotations

from pathlib import Path

from test.architecture.jira_env_routing_scan import (
    EnvRoutingHit,
    find_env_routing_reachability,
)

FIXTURE_ROOT = (
    Path(__file__).resolve().parent / "fixtures" / "jira_env_routing_chain"
)


def test_product_to_wrapper_to_headless_adapter_is_rejected() -> None:
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_symbols=frozenset(),
    )

    assert hits == [
        EnvRoutingHit(
            entrypoint="product_entrypoint.py",
            via=("wrapper", "headless_adapter"),
            symbol="headless_adapter",
        )
    ]


def test_allowlisted_headless_symbol_is_not_reported() -> None:
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"headless_adapter"}),
        allowlisted_symbols=frozenset({"headless_adapter"}),
    )
    assert hits == []


def test_ordinary_shared_config_import_is_not_env_routing() -> None:
    hits = find_env_routing_reachability(
        FIXTURE_ROOT / "product_entrypoint.py",
        package_root=FIXTURE_ROOT,
        forbidden_modules=frozenset({"infrastructure.config"}),
        allowlisted_symbols=frozenset(),
    )
    assert hits == []
