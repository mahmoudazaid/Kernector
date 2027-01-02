"""Extensible, domain-agnostic code-relationship registry for evaluation.

Frappe-specific names stay framework extensions and map onto canonical
relationship kinds. The registry does not encode Jira, requirement, or
test impact semantics.
"""

from __future__ import annotations

CANONICAL_RELATIONSHIPS = frozenset(
    {
        "imports",
        "calls",
        "inherits",
        "implements",
        "registers_hook",
        "invokes_api",
        "consumes_schema",
        "cross_repository_dependency",
    }
)

# Evaluation aliases used by earlier typed-evidence tests and extractors.
_CORE_ALIASES = {
    "registers": "registers_hook",
    "contains": "contains",
}

# Frappe names remain framework extensions, not core kinds.
FRAMEWORK_EXTENSIONS: dict[str, dict[str, str]] = {
    "frappe": {
        "whitelisted_method": "invokes_api",
        "js_to_python_api": "invokes_api",
        "doctype_list_js": "registers_hook",
        "doctype_js": "registers_hook",
        "app_include_js": "registers_hook",
        "app_include_css": "registers_hook",
        "after_install": "registers_hook",
        "after_migrate": "registers_hook",
        "cross_repository_document_binding": "cross_repository_dependency",
    }
}

_EXTRA_RELATIONSHIPS: dict[str, str] = {}


def register_relationship(name: str, canonical: str) -> None:
    """Register an additional relationship alias.

    Args:
        name (str): Alias or framework-specific relationship name.
        canonical (str): Canonical or evaluation relationship kind.
    """
    key = str(name).strip()
    value = str(canonical).strip()
    if not key or not value:
        raise ValueError("relationship name and canonical kind are required")
    _EXTRA_RELATIONSHIPS[key] = value


def canonicalize_relationship(relationship: str) -> str:
    """Return the canonical relationship kind for a reported name.

    Args:
        relationship (str): Reported relationship or framework extension.

    Returns:
        str: Canonical kind, or the stripped input when unmapped.
    """
    text = str(relationship or "").strip()
    if text in CANONICAL_RELATIONSHIPS:
        return text
    if text in _CORE_ALIASES:
        return _CORE_ALIASES[text]
    if text in _EXTRA_RELATIONSHIPS:
        return _EXTRA_RELATIONSHIPS[text]
    for mapping in FRAMEWORK_EXTENSIONS.values():
        mapped = mapping.get(text)
        if mapped:
            return mapped
    return text


def relationship_supported(relationship: str) -> bool:
    """Return True when a relationship is canonical, aliased, or extended.

    Args:
        relationship (str): Reported relationship name.

    Returns:
        bool: True when the registry recognizes the relationship.
    """
    canonical = canonicalize_relationship(relationship)
    return (
        canonical in CANONICAL_RELATIONSHIPS
        or canonical in _CORE_ALIASES.values()
        or canonical in _EXTRA_RELATIONSHIPS.values()
    )
