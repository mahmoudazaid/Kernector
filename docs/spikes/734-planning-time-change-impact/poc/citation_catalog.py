"""Compact citation-support catalog for spike impact queries.

The catalog restates validator ``supports_targets`` / ``supports_kinds`` for
evidence visible in the supplied context. It does not change validation
strictness and does not treat Graphify IDs as Jira, requirement, or test
support.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from contracts.citation_validation import CitationContext, canonicalize_identifier

_ID_KEYS = (
    "artifact_id",
    "source_id",
    "target_id",
    "item_id",
    "evidence_id",
    "key",
)
_MAX_VISIBLE = 60
_MAX_CATALOG_CHARS = 2500


def visible_citation_ids(
    context: CitationContext,
    *,
    assemble_bundle: Any = None,
    relationship_items: Sequence[Any] = (),
    assemble_summary: str = "",
    relationship_summary: str = "",
    source_id: str | None = None,
    extra_ids: Sequence[str] = (),
    max_visible: int = _MAX_VISIBLE,
) -> tuple[str, ...]:
    """
    Collect index IDs present in the supplied evidence context.

    Args:
        context (CitationContext): Citation index used by the validator.
        assemble_bundle (Any): Assemble output, structured or opaque.
        relationship_items (Sequence[Any]): Relationship records in the query.
        assemble_summary (str): Serialized assemble text.
        relationship_summary (str): Serialized relationship text.
        source_id (str | None): Case source identifier.
        extra_ids (Sequence[str]): Additional IDs such as Graphify hits.
        max_visible (int): Cap so the catalog cannot consume the whole budget.

    Returns:
        tuple[str, ...]: Canonical index IDs, source first, then others.
    """
    index_ids = tuple(context.index)
    found: list[str] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        if not raw:
            return
        canonical = canonicalize_identifier(str(raw).strip(), context)
        if canonical in context.index and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)

    _add(source_id)
    for extra in extra_ids:
        _add(extra)
    for ident in _walk_ids(assemble_bundle):
        _add(ident)
    for item in relationship_items:
        for ident in _walk_ids(item):
            _add(ident)
    haystack = f"{assemble_summary}\n{relationship_summary}"
    for artifact_id in index_ids:
        if artifact_id and artifact_id in haystack:
            _add(artifact_id)
    if not found:
        for artifact_id in index_ids[:max_visible]:
            _add(artifact_id)
    return tuple(found[:max_visible])


def format_citation_support_catalog(
    context: CitationContext,
    *,
    visible_ids: Sequence[str],
    max_chars: int = _MAX_CATALOG_CHARS,
) -> str:
    """
    Render validator support rules for visible evidence IDs.

    Args:
        context (CitationContext): Citation index used by the validator.
        visible_ids (Sequence[str]): Evidence IDs to include.
        max_chars (int): Character cap for the catalog body.

    Returns:
        str: One catalog line per visible indexed artifact.
    """
    lines: list[str] = []
    used = 0
    omitted = 0
    for raw_id in visible_ids:
        artifact_id = canonicalize_identifier(str(raw_id).strip(), context)
        entry = context.index.get(artifact_id)
        if entry is None:
            continue
        kinds = ",".join(sorted(entry.supports_kinds)) or "(none)"
        supports = ",".join(sorted(entry.supports_targets)) or "(none)"
        line = f"{artifact_id} kinds={kinds} supports={supports}"
        extra = len(line) + (1 if lines else 0)
        if used + extra > max_chars:
            omitted += 1
            continue
        lines.append(line)
        used += extra
    if omitted:
        trailer = f"... catalog omitted {omitted} additional entries"
        if used + len(trailer) + 1 <= max_chars or not lines:
            lines.append(trailer)
    return "\n".join(lines)


def case_citation_catalog(
    context: CitationContext,
    *,
    assemble_bundle: Any = None,
    relationship_items: Sequence[Any] = (),
    assemble_summary: str = "",
    relationship_summary: str = "",
    source_id: str | None = None,
    extra_ids: Sequence[str] = (),
) -> str:
    """
    Build the catalog body for one evaluation case.

    Args:
        context (CitationContext): Citation index used by the validator.
        assemble_bundle (Any): Assemble output.
        relationship_items (Sequence[Any]): Relationship records.
        assemble_summary (str): Serialized assemble text.
        relationship_summary (str): Serialized relationship text.
        source_id (str | None): Case source identifier.
        extra_ids (Sequence[str]): Additional visible IDs.

    Returns:
        str: Catalog body, possibly empty when the index is empty.
    """
    visible = visible_citation_ids(
        context,
        assemble_bundle=assemble_bundle,
        relationship_items=relationship_items,
        assemble_summary=assemble_summary,
        relationship_summary=relationship_summary,
        source_id=source_id,
        extra_ids=extra_ids,
    )
    return format_citation_support_catalog(context, visible_ids=visible)


def _walk_ids(value: Any) -> Iterable[str]:
    if value is None:
        return
    if isinstance(value, str):
        text = value.strip()
        if text:
            yield text
        return
    if isinstance(value, dict):
        for key in _ID_KEYS:
            raw = value.get(key)
            if isinstance(raw, str) and raw.strip():
                yield raw
        for nested in value.values():
            if isinstance(nested, (dict, list, tuple)):
                yield from _walk_ids(nested)
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _walk_ids(item)
        return
    for key in _ID_KEYS:
        raw = getattr(value, key, None)
        if isinstance(raw, str) and raw.strip():
            yield raw
    sections = getattr(value, "sections", None)
    if isinstance(sections, dict):
        yield from _walk_ids(sections)
    items = getattr(value, "items", None)
    if callable(items):
        return
    if items is not None:
        yield from _walk_ids(items)
    included = getattr(value, "included_items", None)
    if included is not None:
        yield from _walk_ids(included)
