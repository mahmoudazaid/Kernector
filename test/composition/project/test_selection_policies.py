"""Composition loading of context selection policies (#674)."""

from __future__ import annotations

from dataclasses import replace

from composition.project.selection_policies import (
    build_context_selection_policy_registry,
)
from infrastructure.config import DomainToolSettings, load_settings


def test_software_delivery_pack_registers_three_purposes() -> None:
    settings = replace(
        load_settings(),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
    )
    registry = build_context_selection_policy_registry(settings)
    assert set(registry.policies) == {
        "test_design",
        "implementation_context",
        "requirement_status",
    }
    assert "answer" not in registry.policies
    assert "test_generation" not in registry.policies
    assert registry.get("test_design") is not None
    assert registry.get("test_design").roles_for("operations") == ()
    assert registry.get("implementation_context").derived_sections == (
        "technology_profile",
    )


def test_disabled_packs_yield_empty_registry() -> None:
    settings = replace(
        load_settings(),
        domain_tools=DomainToolSettings(enabled_packs=()),
    )
    registry = build_context_selection_policy_registry(settings)
    assert registry.policies == {}
