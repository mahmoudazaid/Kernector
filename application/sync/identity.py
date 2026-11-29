"""Pure resolution of listed connector documents to logical source identities."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from domain.knowledge import (
    ConnectorDocument,
    SourceIdentity,
    SourceReference,
    SourceType,
)


@dataclass(frozen=True, slots=True)
class IdentityResolution:
    """Result of resolving one listed connector document.

    ``logical_reference`` is set on success. ``previous_reference`` is set when
    the logical key remints (Jira project/key moves). ``error`` is a stable
    machine code on fail-closed outcomes (``ambiguous_identity``,
    ``external_id_rebind``).
    """

    listed_reference: SourceReference
    logical_reference: SourceReference | None
    previous_locator: str | None
    previous_reference: SourceReference | None
    restored: bool
    error: str | None


def resolve_identities(
    listed: Sequence[ConnectorDocument],
    bound: Sequence[SourceIdentity],
    catalogued: Sequence[SourceReference],
) -> tuple[IdentityResolution, ...]:
    """Resolve each listed document to a logical ``SourceReference``.

    Resolution order within one connection:

    1. ``external_id`` match (active or removed)
    2. ``renamed_from`` locator match among active identities in the same scope
    3. proposed reference already bound or catalogued
    4. otherwise mint the proposed reference as new

    Ambiguous matches and attempts to rebind an existing logical reference to a
    different ``external_id`` fail closed.

    Jira ``source_id`` encodes mutable project/key, so an ``external_id`` match
    remints the logical reference to the listed id when it changes. Drive and
    other providers keep the prior logical reference.
    """
    by_external = _index_by_external(bound)
    active_by_scope_locator = _index_active_by_scope_locator(bound)
    bound_by_reference = {identity.reference: identity for identity in bound}
    catalogued_refs = set(catalogued)
    return tuple(
        _resolve_one(
            document,
            by_external=by_external,
            active_by_scope_locator=active_by_scope_locator,
            bound_by_reference=bound_by_reference,
            catalogued_refs=catalogued_refs,
        )
        for document in listed
    )


def _resolve_one(
    document: ConnectorDocument,
    *,
    by_external: dict[str, list[SourceIdentity]],
    active_by_scope_locator: dict[tuple[str, str], list[SourceIdentity]],
    bound_by_reference: dict[SourceReference, SourceIdentity],
    catalogued_refs: set[SourceReference],
) -> IdentityResolution:
    listed_reference = document.reference

    if document.external_id is not None:
        matches = by_external.get(document.external_id, [])
        if len(matches) > 1:
            return _failed(listed_reference, "ambiguous_identity")
        if len(matches) == 1:
            identity = matches[0]
            if (
                listed_reference.source_type == SourceType.JIRA
                and listed_reference != identity.reference
            ):
                return _success(
                    listed_reference,
                    listed_reference,
                    previous_locator=_previous_locator(identity, document),
                    previous_reference=identity.reference,
                    restored=identity.state == "removed",
                )
            return _success(
                listed_reference,
                identity.reference,
                previous_locator=_previous_locator(identity, document),
                previous_reference=None,
                restored=identity.state == "removed",
            )

    if document.renamed_from is not None and document.scope is not None:
        key = (document.scope, document.renamed_from)
        matches = active_by_scope_locator.get(key, [])
        if len(matches) > 1:
            return _failed(listed_reference, "ambiguous_identity")
        if len(matches) == 1:
            identity = matches[0]
            if (
                document.external_id is not None
                and identity.external_id is not None
                and identity.external_id != document.external_id
            ):
                return _failed(listed_reference, "external_id_rebind")
            return _success(
                listed_reference,
                identity.reference,
                previous_locator=_previous_locator(identity, document),
                previous_reference=None,
                restored=False,
            )

    existing = bound_by_reference.get(listed_reference)
    if existing is not None:
        if (
            document.external_id is not None
            and existing.external_id is not None
            and existing.external_id != document.external_id
        ):
            return _failed(listed_reference, "external_id_rebind")
        return _success(
            listed_reference,
            listed_reference,
            previous_locator=_previous_locator(existing, document),
            previous_reference=None,
            restored=existing.state == "removed",
        )

    if listed_reference in catalogued_refs:
        return _success(
            listed_reference,
            listed_reference,
            previous_locator=None,
            previous_reference=None,
            restored=False,
        )

    return _success(
        listed_reference,
        listed_reference,
        previous_locator=None,
        previous_reference=None,
        restored=False,
    )


def _previous_locator(
    identity: SourceIdentity, document: ConnectorDocument
) -> str | None:
    listed_locator = document.locator
    if listed_locator is None or listed_locator == identity.locator:
        return None
    return identity.locator


def _success(
    listed_reference: SourceReference,
    logical_reference: SourceReference,
    *,
    previous_locator: str | None,
    previous_reference: SourceReference | None,
    restored: bool,
) -> IdentityResolution:
    return IdentityResolution(
        listed_reference=listed_reference,
        logical_reference=logical_reference,
        previous_locator=previous_locator,
        previous_reference=previous_reference,
        restored=restored,
        error=None,
    )


def _failed(listed_reference: SourceReference, error: str) -> IdentityResolution:
    return IdentityResolution(
        listed_reference=listed_reference,
        logical_reference=None,
        previous_locator=None,
        previous_reference=None,
        restored=False,
        error=error,
    )


def _index_by_external(
    bound: Sequence[SourceIdentity],
) -> dict[str, list[SourceIdentity]]:
    index: dict[str, list[SourceIdentity]] = {}
    for identity in bound:
        if identity.external_id is None:
            continue
        index.setdefault(identity.external_id, []).append(identity)
    return index


def _index_active_by_scope_locator(
    bound: Sequence[SourceIdentity],
) -> dict[tuple[str, str], list[SourceIdentity]]:
    index: dict[tuple[str, str], list[SourceIdentity]] = {}
    for identity in bound:
        if identity.state != "active":
            continue
        index.setdefault((identity.scope, identity.locator), []).append(identity)
    return index
