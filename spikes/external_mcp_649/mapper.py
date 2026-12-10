"""Automatic and explicit semantic mapping from MCP tools to operations."""

from __future__ import annotations

from typing import Any, Mapping

from spikes.external_mcp_649.models import WRITE_OPERATIONS

# Heuristic name fragments → operation (candidates only; never schema_supported alone).
_AUTO_HINTS: tuple[tuple[str, str], ...] = (
    ("assignable", "discover_assignable_users"),
    ("issue_type", "discover_issue_types"),
    ("issuetype", "discover_issue_types"),
    ("create_meta", "discover_create_fields"),
    ("createmeta", "discover_create_fields"),
    ("priority", "discover_priorities"),
    ("severity", "discover_severities"),
    ("component", "discover_components"),
    ("allowed", "discover_custom_field_allowed_values"),
    ("linktype", "discover_link_types"),
    ("link_type", "discover_link_types"),
    ("transition", "discover_transitions"),
    ("createissue", "create_work_item"),
    ("create_issue", "create_work_item"),
    ("create_work", "create_work_item"),
    ("updateissue", "update_work_item"),
    ("update_issue", "update_work_item"),
    ("editjiraissue", "update_work_item"),
    ("searchissues", "search_work_items"),
    ("search_issue", "search_work_items"),
)


def discovered_tool_names(
    discovered_tools: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
) -> set[str]:
    names: set[str] = set()
    for tool in discovered_tools:
        name = tool.get("name")
        if isinstance(name, str) and name:
            names.add(name)
    return names


def auto_map_candidates(
    discovered_tools: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
) -> dict[str, str]:
    """Return operation → tool name candidates from schema names (not evidence)."""
    candidates: dict[str, str] = {}
    for tool in discovered_tools:
        name = str(tool.get("name") or "")
        haystack = name.lower().replace("-", "_")
        for fragment, operation in _AUTO_HINTS:
            if fragment in haystack and operation not in candidates:
                candidates[operation] = name
    return candidates


def resolve_mapping(
    *,
    operation: str,
    explicit: Mapping[str, str],
    automatic: Mapping[str, str],
    discovered_names: set[str],
) -> tuple[str | None, str]:
    """Return (tool_identity, mapping_kind).

    Explicit mappings must name a tool present in the sanitized inventory.
    Automatic matches are candidates only (never treated as confirmed).
    Write operations require an explicit in-inventory mapping.
    """
    if operation in explicit and explicit[operation]:
        mapped = explicit[operation]
        if mapped not in discovered_names:
            return None, "unmapped"
        return mapped, "explicit"
    if operation in WRITE_OPERATIONS:
        return None, "unmapped"
    if operation in automatic and automatic[operation]:
        mapped = automatic[operation]
        if mapped not in discovered_names:
            return None, "unmapped"
        return mapped, "automatic"
    return None, "unmapped"
