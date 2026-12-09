"""Automatic and explicit semantic mapping from MCP tools to operations."""

from __future__ import annotations

from typing import Any, Mapping

from spikes.external_mcp_649.models import WRITE_OPERATIONS

# Heuristic name fragments → operation (candidates only; writes need explicit).
_AUTO_HINTS: tuple[tuple[str, str], ...] = (
    ("assignable", "discover_assignable_users"),
    ("user", "discover_assignable_users"),
    ("issue_type", "discover_issue_types"),
    ("issuetype", "discover_issue_types"),
    ("create_meta", "discover_create_fields"),
    ("createmeta", "discover_create_fields"),
    ("field", "discover_create_fields"),
    ("priority", "discover_priorities"),
    ("severity", "discover_severities"),
    ("component", "discover_components"),
    ("allowed", "discover_custom_field_allowed_values"),
    ("link", "discover_link_types"),
    ("transition", "discover_transitions"),
    ("create_issue", "create_work_item"),
    ("createissue", "create_work_item"),
    ("create_work", "create_work_item"),
    ("update_issue", "update_work_item"),
    ("updateissue", "update_work_item"),
    ("search", "search_work_items"),
    ("jql", "search_work_items"),
)


def auto_map_candidates(
    discovered_tools: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
) -> dict[str, str]:
    """Return operation → tool name candidates from schema names/descriptions."""
    candidates: dict[str, str] = {}
    for tool in discovered_tools:
        name = str(tool.get("name") or "")
        description = str(tool.get("description") or "")
        haystack = f"{name} {description}".lower()
        for fragment, operation in _AUTO_HINTS:
            if fragment in haystack and operation not in candidates:
                candidates[operation] = name
    return candidates


def resolve_mapping(
    *,
    operation: str,
    explicit: Mapping[str, str],
    automatic: Mapping[str, str],
) -> tuple[str | None, str]:
    """Return (tool_identity, mapping_kind).

    Write operations require an explicit mapping; automatic alone is insufficient.
    """
    if operation in explicit and explicit[operation]:
        return explicit[operation], "explicit"
    if operation in WRITE_OPERATIONS:
        return None, "unmapped"
    if operation in automatic and automatic[operation]:
        return automatic[operation], "automatic"
    return None, "unmapped"
