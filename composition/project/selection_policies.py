"""Load context selection policies from allowlisted, enabled packs (#674)."""

from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence

from application.errors import ConfigurationError
from domain.project.selection_policy import (
    ContextSelectionPolicy,
    ContextSelectionPolicyRegistry,
)
from infrastructure.config import Settings

SUPPORTED_CONTEXT_SELECTION_POLICY_PACKS: dict[str, str] = {
    "software-delivery": (
        "packs.software_delivery.registration:build_context_selection_policies"
    ),
}


def build_context_selection_policy_registry(
    settings: Settings,
    *,
    supported: Mapping[str, str] | None = None,
) -> ContextSelectionPolicyRegistry:
    """Return policies from enabled packs, or an empty registry when none.

    Pack modules are imported only when their id is in
    ``settings.domain_tools.enabled_packs``. Duplicate purposes across packs
    raise :class:`ConfigurationError`.
    """
    targets = (
        SUPPORTED_CONTEXT_SELECTION_POLICY_PACKS if supported is None else supported
    )
    policies: list[ContextSelectionPolicy] = []
    seen: set[str] = set()
    for pack_id in settings.domain_tools.enabled_packs:
        target = targets.get(pack_id)
        if target is None:
            continue
        module_name, _, attr = target.partition(":")
        if not module_name or not attr:
            raise ConfigurationError("invalid context selection policy pack target")
        built = getattr(importlib.import_module(module_name), attr)()
        if not isinstance(built, Sequence):
            raise ConfigurationError(
                "context selection policy builder must return a sequence"
            )
        for policy in built:
            if not isinstance(policy, ContextSelectionPolicy):
                raise ConfigurationError(
                    "context selection policy builder returned a non-policy value"
                )
            if policy.purpose in seen:
                raise ConfigurationError(
                    f"duplicate purpose registration: {policy.purpose}"
                )
            seen.add(policy.purpose)
            policies.append(policy)
    try:
        return ContextSelectionPolicyRegistry.from_policies(policies)
    except Exception as exc:  # noqa: BLE001 — surface as configuration
        raise ConfigurationError(str(exc)) from exc
