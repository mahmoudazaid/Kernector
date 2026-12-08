"""Offline ownership-verified Chroma workspace layout migration (#448/#574)."""

from __future__ import annotations

import shutil
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence, Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from domain.knowledge import CatalogDocument, CatalogStatus, EmbeddedChunk
from domain.ports import DocumentCatalog
from infrastructure.catalog.workspace import require_workspace_id
from infrastructure.config import ChromaSettings, Settings
from infrastructure.vectorstore.chroma import ChromaVectorStore
from infrastructure.vectorstore.workspace_path import (
    workspace_chroma_dir_name,
    workspace_chroma_persist_path,
)

LAYOUT_MARKER = ".kernector-chroma-workspace-layout-v1"
STAGING_DIRNAME = ".migrate-staging"


class ChromaMigrateError(RuntimeError):
    """Offline Chroma workspace migration failed."""


MERGE_ACTION_COPY_MISSING = "copy_missing"
MERGE_ACTION_ALREADY_HEALTHY = "already_healthy"
MERGE_ACTION_ALREADY_DEGRADED = "already_degraded"
MERGE_ACTION_DEGRADE_COLLISION = "degrade_collision"
MERGE_ACTION_DEGRADE_MISSING_LEGACY = "degrade_missing_legacy"
MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE = "degrade_incompatible_profile"
MERGE_ACTION_DEGRADE_UNPROVEN = "degrade_unproven_ownership_or_profile"


@dataclass(frozen=True, slots=True)
class StoredVectorRecord:
    """One vector-store chunk identity for merge planning (#574)."""

    record_id: str
    source_type: str
    source_id: str
    chunk_index: int
    chunk_sha256: str | None
    embedding_profile: str | None


@dataclass(frozen=True, slots=True)
class SourceMergeReport:
    """Per-source dry-run / execute diagnostic row (#574)."""

    source_id: str
    source_type: str
    catalog_status: str | None
    catalog_chunk_count: int | None
    workspace_vector_count: int
    workspace_chunk_ids: tuple[str, ...]
    legacy_vector_count: int
    legacy_chunk_ids: tuple[str, ...]
    action: str
    reason: str


@dataclass(frozen=True, slots=True)
class ChromaMergeDiagnostic:
    """Non-mutating merge plan across catalog sources (#574)."""

    owner_workspace_id: str
    sources: tuple[SourceMergeReport, ...]


@dataclass(frozen=True, slots=True)
class ChromaMigrateResult:
    """Outcome of a migrate attempt."""

    owner_workspace_id: str
    published_path: Path
    chunk_count: int
    already_published: bool = False
    skipped_no_legacy: bool = False
    diagnostic: ChromaMergeDiagnostic | None = None


def _source_key(source_type: str, source_id: str) -> tuple[str, str]:
    return (source_type, source_id)


def _group_chunks(
    chunks: Sequence[StoredVectorRecord],
) -> Mapping[tuple[str, str], tuple[StoredVectorRecord, ...]]:
    grouped: dict[tuple[str, str], list[StoredVectorRecord]] = defaultdict(list)
    for chunk in chunks:
        grouped[_source_key(chunk.source_type, chunk.source_id)].append(chunk)
    return {
        key: tuple(sorted(values, key=lambda item: (item.chunk_index, item.record_id)))
        for key, values in grouped.items()
    }


def _chunk_ids(chunks: Sequence[StoredVectorRecord]) -> tuple[str, ...]:
    return tuple(chunk.record_id for chunk in chunks)


def _plan_one_source(
    document: CatalogDocument,
    *,
    legacy: Sequence[StoredVectorRecord],
    workspace: Sequence[StoredVectorRecord],
    current_embedding_profile: str,
    acceptable_processing_fingerprints: AbstractSet[str] | None = None,
    acceptable_embedding_profiles: AbstractSet[str] | None = None,
) -> SourceMergeReport:
    reference = document.reference
    source_type = str(reference.source_type)
    source_id = reference.source_id
    expected = document.chunk_count
    workspace_ids = _chunk_ids(workspace)
    legacy_ids = _chunk_ids(legacy)
    base = dict(
        source_id=source_id,
        source_type=source_type,
        catalog_status=document.status.value,
        catalog_chunk_count=expected,
        workspace_vector_count=len(workspace),
        workspace_chunk_ids=workspace_ids,
        legacy_vector_count=len(legacy),
        legacy_chunk_ids=legacy_ids,
    )
    allowed_profiles = (
        frozenset(acceptable_embedding_profiles)
        if acceptable_embedding_profiles is not None
        else frozenset({current_embedding_profile})
    )

    if document.status is CatalogStatus.DEGRADED:
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_ALREADY_DEGRADED,
            reason="catalog source is already DEGRADED; no merge action",
        )

    if document.status is not CatalogStatus.READY:
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_ALREADY_HEALTHY,
            reason="catalog source is not READY; no merge action",
        )

    if expected == 0:
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_ALREADY_HEALTHY,
            reason="catalog chunk_count is 0",
        )

    workspace_by_id = {chunk.record_id: chunk for chunk in workspace}
    missing = [chunk for chunk in legacy if chunk.record_id not in workspace_by_id]
    overlapping = [
        chunk for chunk in legacy if chunk.record_id in workspace_by_id
    ]

    # Profile / fingerprint proof must run before the already-healthy
    # cardinality short-circuit so stage→publish / classify (same inventory
    # twice) cannot seal fingerprint-incompatible READY rows (#574).
    proof_chunks = legacy if legacy else workspace

    def _profile_missing(value: str | None) -> bool:
        return value is None or not str(value).strip()

    if proof_chunks:
        missing_profiles = [
            _profile_missing(chunk.embedding_profile) for chunk in proof_chunks
        ]
        all_profiles_missing = all(missing_profiles)
        any_profile_missing = any(missing_profiles)
        if any_profile_missing and not all_profiles_missing:
            # Mixed annotated + true-legacy rows cannot prove whole-source ownership.
            return SourceMergeReport(
                **base,
                action=MERGE_ACTION_DEGRADE_UNPROVEN,
                reason="legacy chunk(s) missing embedding_profile metadata",
            )

        if not all_profiles_missing:
            if any(
                chunk.embedding_profile not in allowed_profiles
                for chunk in proof_chunks
            ):
                reason = (
                    "System AI embedding defaults are not configured; cannot prove "
                    "legacy embedding_profile (reindex after configuring System AI)"
                    if current_embedding_profile == _SYSTEM_AI_UNAVAILABLE_PROFILE
                    else (
                        "legacy embedding_profile does not match current "
                        "runtime profile"
                    )
                )
                return SourceMergeReport(
                    **base,
                    action=MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE,
                    reason=reason,
                )
        elif acceptable_processing_fingerprints is not None:
            # True-legacy vectors lack embedding_profile. NULL fingerprints
            # are incompatible (same as runtime READY checks): refuse copy /
            # already-healthy so a different embedding dimension cannot crash
            # the workspace collection (#574).
            stored_fp = document.processing_fingerprint
            if (
                stored_fp is None
                or stored_fp not in acceptable_processing_fingerprints
            ):
                reason = (
                    "System AI embedding defaults are not configured; cannot prove "
                    "true-legacy processing_fingerprint (reindex after configuring "
                    "System AI)"
                    if current_embedding_profile == _SYSTEM_AI_UNAVAILABLE_PROFILE
                    else (
                        "catalog processing_fingerprint is missing or incompatible "
                        "with the current runtime profile; refusing true-legacy "
                        "copy"
                    )
                )
                return SourceMergeReport(
                    **base,
                    action=MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE,
                    reason=reason,
                )

    if len(workspace) == expected and (
        not workspace_ids or len(workspace_ids) == expected
    ):
        # Healthy when workspace already holds the expected cardinality and
        # profile / fingerprint proof above succeeded. Stale legacy copies
        # with the same chunk ids are not collisions when no copy is needed
        # (#574 preserve valid post-upgrade / resynced workspace vectors).
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_ALREADY_HEALTHY,
            reason="workspace vector count matches catalog chunk_count",
        )

    # Collisions only matter when a copy is needed (workspace incomplete).
    for legacy_chunk in overlapping:
        existing = workspace_by_id[legacy_chunk.record_id]
        if (
            existing.chunk_sha256 != legacy_chunk.chunk_sha256
            or existing.embedding_profile != legacy_chunk.embedding_profile
        ):
            return SourceMergeReport(
                **base,
                action=MERGE_ACTION_DEGRADE_COLLISION,
                reason=(
                    f"chunk id {legacy_chunk.record_id} collides with a different "
                    "workspace vector (chunk_sha256 or embedding_profile mismatch)"
                ),
            )

    if not legacy:
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_DEGRADE_MISSING_LEGACY,
            reason="workspace is incomplete and legacy store has no chunks for source",
        )

    recovered_count = len(workspace) + len(missing)
    if recovered_count < expected or len(legacy) < expected:
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_DEGRADE_MISSING_LEGACY,
            reason=(
                f"legacy has {len(legacy)} compatible chunk(s) but catalog expects "
                f"{expected}; refusing partial copy"
            ),
        )

    if not missing and len(workspace) >= expected:
        return SourceMergeReport(
            **base,
            action=MERGE_ACTION_ALREADY_HEALTHY,
            reason="all expected chunks already present in workspace",
        )

    return SourceMergeReport(
        **base,
        action=MERGE_ACTION_COPY_MISSING,
        reason=f"copy {len(missing)} missing compatible legacy chunk(s) into workspace",
    )


def plan_chroma_workspace_merge(
    *,
    owner_workspace_id: str,
    catalog: DocumentCatalog,
    legacy_chunks: Sequence[StoredVectorRecord],
    workspace_chunks: Sequence[StoredVectorRecord],
    current_embedding_profile: str,
    acceptable_processing_fingerprints: AbstractSet[str] | None = None,
    acceptable_embedding_profiles: AbstractSet[str] | None = None,
) -> ChromaMergeDiagnostic:
    """Build a non-mutating per-source merge diagnostic (#574).

    Does not write vectors, catalog rows, or the layout marker. Callers inject
    catalog + chunk inventories collected from legacy/workspace stores.
    """
    if not isinstance(current_embedding_profile, str) or not current_embedding_profile.strip():
        raise ChromaMigrateError(
            "current_embedding_profile must be a non-empty string"
        )
    legacy_by_source = _group_chunks(legacy_chunks)
    workspace_by_source = _group_chunks(workspace_chunks)
    reports: list[SourceMergeReport] = []
    for document in catalog.all():
        key = _source_key(str(document.reference.source_type), document.reference.source_id)
        reports.append(
            _plan_one_source(
                document,
                legacy=legacy_by_source.get(key, ()),
                workspace=workspace_by_source.get(key, ()),
                current_embedding_profile=current_embedding_profile,
                acceptable_processing_fingerprints=acceptable_processing_fingerprints,
                acceptable_embedding_profiles=acceptable_embedding_profiles,
            )
        )
    reports.sort(key=lambda row: (row.source_type, row.source_id))
    return ChromaMergeDiagnostic(
        owner_workspace_id=owner_workspace_id,
        sources=tuple(reports),
    )


_DEGRADE_ACTIONS = frozenset(
    {
        MERGE_ACTION_DEGRADE_COLLISION,
        MERGE_ACTION_DEGRADE_MISSING_LEGACY,
        MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE,
        MERGE_ACTION_DEGRADE_UNPROVEN,
    }
)


def _mark_catalog_degraded(
    catalog: DocumentCatalog,
    document: CatalogDocument,
    *,
    reason: str,
    clock: Callable[[], datetime],
) -> None:
    catalog.upsert(
        replace(
            document,
            status=CatalogStatus.DEGRADED,
            error=reason,
            updated_at=clock(),
        )
    )


_TERMINAL_MERGE_ACTIONS = frozenset(
    {
        MERGE_ACTION_COPY_MISSING,
        MERGE_ACTION_ALREADY_HEALTHY,
        MERGE_ACTION_ALREADY_DEGRADED,
        *_DEGRADE_ACTIONS,
    }
)


def should_write_layout_marker(
    diagnostic: ChromaMergeDiagnostic,
    *,
    legacy_vector_count: int,
    workspace_vector_count: int,
) -> bool:
    """Return whether an execute pass may publish the layout marker (#574 S3).

    Every in-scope source must be classified (recovered / already-healthy /
    ``DEGRADED``). An empty catalog while legacy vectors remain blocks the
    marker so unresolved legacy content is not silently sealed.
    """
    if not diagnostic.sources:
        return legacy_vector_count == 0
    if any(row.action not in _TERMINAL_MERGE_ACTIONS for row in diagnostic.sources):
        return False
    _ = workspace_vector_count  # reserved for future empty-workspace checks
    return True


def execute_chroma_workspace_merge(
    *,
    owner_workspace_id: str,
    catalog: DocumentCatalog,
    legacy_chunks: Sequence[StoredVectorRecord],
    workspace_chunks: Sequence[StoredVectorRecord],
    current_embedding_profile: str,
    load_legacy_embedded: Callable[[Sequence[str]], Sequence[EmbeddedChunk]],
    upsert_workspace: Callable[[Sequence[EmbeddedChunk]], None],
    clock: Callable[[], datetime],
    workspace_record_ids: Callable[[], AbstractSet[str]] | None = None,
    acceptable_processing_fingerprints: AbstractSet[str] | None = None,
    acceptable_embedding_profiles: AbstractSet[str] | None = None,
) -> ChromaMergeDiagnostic:
    """Apply a whole-source proven merge plan (#574).

    Validates each source via :func:`plan_chroma_workspace_merge` before any
    write for that source. Collision / unproven / incompatible / partial-legacy
    sources are marked ``DEGRADED`` with no vector writes. ``copy_missing``
    sources copy every missing chunk in one upsert batch (no partial source).
    After each copy, when ``workspace_record_ids`` is provided, completion
    verify requires every expected recovered id to be present.
    """
    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id=owner_workspace_id,
        catalog=catalog,
        legacy_chunks=legacy_chunks,
        workspace_chunks=workspace_chunks,
        current_embedding_profile=current_embedding_profile,
        acceptable_processing_fingerprints=acceptable_processing_fingerprints,
        acceptable_embedding_profiles=acceptable_embedding_profiles,
    )
    documents = {
        (str(doc.reference.source_type), doc.reference.source_id): doc
        for doc in catalog.all()
    }
    workspace_by_id = {chunk.record_id: chunk for chunk in workspace_chunks}
    legacy_by_source = _group_chunks(legacy_chunks)

    for report in diagnostic.sources:
        key = _source_key(report.source_type, report.source_id)
        document = documents.get(key)
        if document is None:
            continue
        if report.action in _DEGRADE_ACTIONS:
            _mark_catalog_degraded(
                catalog, document, reason=report.reason, clock=clock
            )
            continue
        if report.action != MERGE_ACTION_COPY_MISSING:
            continue
        legacy = legacy_by_source.get(key, ())
        missing_ids = [
            chunk.record_id
            for chunk in legacy
            if chunk.record_id not in workspace_by_id
        ]
        if not missing_ids:
            continue
        embedded = tuple(load_legacy_embedded(missing_ids))
        if len(embedded) != len(missing_ids):
            raise ChromaMigrateError(
                f"legacy load returned {len(embedded)} chunk(s) for source "
                f"{report.source_id!r}; expected {len(missing_ids)}"
            )
        upsert_workspace(embedded)
        expected_ids = {chunk.record_id for chunk in legacy}
        if workspace_record_ids is not None:
            present = set(workspace_record_ids())
            missing_after = sorted(expected_ids - present)
            if missing_after:
                raise ChromaMigrateError(
                    f"completion verify failed for source {report.source_id!r}: "
                    f"missing workspace chunk id(s) {missing_after!r}"
                )
            if len(present & expected_ids) != len(expected_ids):
                raise ChromaMigrateError(
                    f"completion verify failed for source {report.source_id!r}: "
                    f"workspace count mismatch for recovered ids"
                )

    return diagnostic


def is_legacy_unscoped_root(root: Path) -> bool:
    """Return whether *root* looks like a pre-#448 unscoped Chroma persist tree."""
    if not root.is_dir():
        return False
    marker = root / LAYOUT_MARKER
    if marker.exists():
        return False
    vendor_names = ("chroma.sqlite3", "chroma.sqlite3-wal", "chroma.sqlite3-shm")
    if any((root / name).exists() for name in vendor_names):
        return True
    children = [p for p in root.iterdir() if not p.name.startswith(".")]
    if not children:
        return False
    hex_only = all(
        len(p.name) >= 2 and all(c in "0123456789abcdef" for c in p.name) and p.is_dir()
        for p in children
    )
    return not hex_only


def verify_historical_ownership(
    *,
    settings: Settings,
    claimed_owner: str,
) -> str:
    """Require *claimed_owner* to match env ``DOCUMENT_CATALOG_WORKSPACE_ID``."""
    try:
        claimed = require_workspace_id(claimed_owner)
    except ValueError as error:
        raise ChromaMigrateError(f"invalid --owner: {error}") from error
    env_raw = settings.document_catalog.workspace_id
    if env_raw is None or not str(env_raw).strip():
        raise ChromaMigrateError(
            "DOCUMENT_CATALOG_WORKSPACE_ID is required to verify historical ownership"
        )
    try:
        env_owner = require_workspace_id(str(env_raw))
    except ValueError as error:
        raise ChromaMigrateError(
            f"DOCUMENT_CATALOG_WORKSPACE_ID invalid: {error}"
        ) from error
    if claimed != env_owner:
        raise ChromaMigrateError(
            "ownership cannot be verified: --owner must equal "
            "DOCUMENT_CATALOG_WORKSPACE_ID"
        )
    return claimed


def _verify_staged_store(staged: Path, collection: str) -> int:
    """Open staged Chroma and return embedded chunk count.

    Uses ``count()`` rather than ``list_embedded_chunks()`` so Compose oneshot
    and already-published re-runs do not load embeddings into memory.
    """
    store = ChromaVectorStore(
        ChromaSettings(persist_path=staged, collection=collection)
    )
    return store.count()


def inventory_stored_vector_records(
    store: ChromaVectorStore,
) -> tuple[StoredVectorRecord, ...]:
    """Build merge-planning inventory from a Chroma store (#574)."""
    return tuple(
        StoredVectorRecord(
            record_id=record_id,
            source_type=source_type,
            source_id=source_id,
            chunk_index=chunk_index,
            chunk_sha256=chunk_sha256,
            embedding_profile=embedding_profile,
        )
        for (
            record_id,
            source_type,
            source_id,
            chunk_index,
            chunk_sha256,
            embedding_profile,
        ) in store.list_stored_identities()
    )


# Sentinel write profile when no READY source needs runtime proof. Never compared
# against stored embedding_profile metadata.
_PROOF_NOT_REQUIRED_PROFILE = "migrate-proof-not-required"
# Sentinel when System AI embedding defaults are missing: empty acceptable sets
# force READY proof to DEGRADED without aborting layout publish (#574 Compose).
_SYSTEM_AI_UNAVAILABLE_PROFILE = "__system_ai_embedding_unavailable__"


def _catalog_needs_runtime_proof(catalog: DocumentCatalog) -> bool:
    """True when any READY row could consult embedding/fingerprint proof."""
    return any(
        document.status is CatalogStatus.READY and int(document.chunk_count or 0) > 0
        for document in catalog.all()
    )


def _runtime_embedding_profiles(
    settings: Settings, *, workspace_id: str
) -> tuple[str, frozenset[str]]:
    """Return (write_profile, acceptable profiles including equivalents).

    Uses the System AI binding for *workspace_id* (same path as ingest /
    retrieve), then expands via ``equivalent_embedding_model_identities`` so
    null-vs-default ``base_url`` fingerprints stamped by a prior upgrade are
    accepted (#574).
    """
    from application.providers.embedding_identity import (
        equivalent_embedding_model_identities,
    )
    from composition.container import build_processing_profile
    from domain.knowledge import fingerprint_embedding_model

    profile = build_processing_profile(settings, workspace_id=workspace_id)
    write_profile = fingerprint_embedding_model(profile.embedding_model)
    acceptable = frozenset(
        fingerprint_embedding_model(identity)
        for identity in equivalent_embedding_model_identities(profile.embedding_model)
    )
    return write_profile, acceptable


def _acceptable_processing_fingerprints(
    settings: Settings, *, workspace_id: str
) -> frozenset[str]:
    from application.providers.embedding_identity import (
        equivalent_processing_fingerprints,
    )
    from composition.container import build_processing_profile

    return equivalent_processing_fingerprints(
        build_processing_profile(settings, workspace_id=workspace_id)
    )


def _resolve_merge_proof_context(
    settings: Settings, *, workspace_id: str, catalog: DocumentCatalog
) -> tuple[str, frozenset[str] | None, frozenset[str]]:
    """Resolve System AI proof context only when READY rows need it.

    Returns ``(write_profile, fingerprints, embedding_profiles)``.
    ``fingerprints`` is ``None`` when no READY proof is required (true-legacy
    fingerprint gate skipped). When System AI defaults are missing, returns
    empty acceptable sets so proof fails closed to DEGRADED while layout
    migrate can still publish and seal the marker (#574).
    """
    if not _catalog_needs_runtime_proof(catalog):
        return _PROOF_NOT_REQUIRED_PROFILE, None, frozenset({_PROOF_NOT_REQUIRED_PROFILE})

    from domain.providers.errors import ProfileError

    try:
        write_profile, embedding_profiles = _runtime_embedding_profiles(
            settings, workspace_id=workspace_id
        )
        fingerprints = _acceptable_processing_fingerprints(
            settings, workspace_id=workspace_id
        )
        return write_profile, fingerprints, embedding_profiles
    except ProfileError:
        return (
            _SYSTEM_AI_UNAVAILABLE_PROFILE,
            frozenset(),
            frozenset(),
        )


def _open_merge_inventories(
    settings: Settings,
    *,
    owner: str,
    root: Path,
    target: Path,
    collection: str,
) -> tuple[
    DocumentCatalog,
    tuple[StoredVectorRecord, ...],
    tuple[StoredVectorRecord, ...],
    str,
    frozenset[str] | None,
    frozenset[str],
    ChromaVectorStore | None,
    ChromaVectorStore | None,
]:
    from composition.container import build_document_catalog

    catalog = build_document_catalog(settings, workspace_id=owner)
    profile, fingerprints, embedding_profiles = _resolve_merge_proof_context(
        settings, workspace_id=owner, catalog=catalog
    )
    legacy_store: ChromaVectorStore | None = None
    workspace_store: ChromaVectorStore | None = None
    legacy_chunks: tuple[StoredVectorRecord, ...] = ()
    workspace_chunks: tuple[StoredVectorRecord, ...] = ()
    if is_legacy_unscoped_root(root):
        legacy_store = ChromaVectorStore(
            ChromaSettings(persist_path=root, collection=collection)
        )
        legacy_chunks = inventory_stored_vector_records(legacy_store)
    if target.exists() and any(target.iterdir()):
        workspace_store = ChromaVectorStore(
            ChromaSettings(persist_path=target, collection=collection)
        )
        workspace_chunks = inventory_stored_vector_records(workspace_store)
    return (
        catalog,
        legacy_chunks,
        workspace_chunks,
        profile,
        fingerprints,
        embedding_profiles,
        legacy_store,
        workspace_store,
    )


def diagnose_chroma_workspace_merge(
    settings: Settings,
    *,
    claimed_owner: str,
) -> ChromaMergeDiagnostic:
    """Non-mutating merge diagnostic for CLI ``--dry-run`` (#574 S4)."""
    owner = verify_historical_ownership(
        settings=settings, claimed_owner=claimed_owner
    )
    root = settings.chroma.persist_path.resolve()
    collection = settings.chroma.collection
    target = workspace_chroma_persist_path(root, owner)
    (
        catalog,
        legacy_chunks,
        workspace_chunks,
        profile,
        fingerprints,
        embedding_profiles,
        _,
        _,
    ) = _open_merge_inventories(
        settings,
        owner=owner,
        root=root,
        target=target,
        collection=collection,
    )
    return plan_chroma_workspace_merge(
        owner_workspace_id=owner,
        catalog=catalog,
        legacy_chunks=legacy_chunks,
        workspace_chunks=workspace_chunks,
        current_embedding_profile=profile,
        acceptable_processing_fingerprints=fingerprints,
        acceptable_embedding_profiles=embedding_profiles,
    )


def format_merge_diagnostic(diagnostic: ChromaMergeDiagnostic) -> str:
    """Stable, greppable per-source diagnostic lines for operators (#574 S4)."""
    lines = [
        f"chroma_merge_diagnostic owner={diagnostic.owner_workspace_id} "
        f"sources={len(diagnostic.sources)}"
    ]
    degraded: list[str] = []
    for row in diagnostic.sources:
        lines.append(
            "source_id={sid} source_type={stype} catalog_status={status} "
            "catalog_chunk_count={ccount} workspace_vector_count={wcount} "
            "workspace_chunk_ids={wids} legacy_vector_count={lcount} "
            "legacy_chunk_ids={lids} action={action} reason={reason}".format(
                sid=row.source_id,
                stype=row.source_type,
                status=row.catalog_status,
                ccount=row.catalog_chunk_count,
                wcount=row.workspace_vector_count,
                wids=",".join(row.workspace_chunk_ids) or "-",
                lcount=row.legacy_vector_count,
                lids=",".join(row.legacy_chunk_ids) or "-",
                action=row.action,
                reason=row.reason,
            )
        )
        if (
            row.action in _DEGRADE_ACTIONS
            or row.action == MERGE_ACTION_ALREADY_DEGRADED
        ):
            degraded.append(row.source_id)
    lines.append(
        "degraded_source_ids=" + (",".join(degraded) if degraded else "-")
    )
    lines.append(
        "hint: merge is automatic; DEGRADED sources need re-sync/reindex"
    )
    return "\n".join(lines)


def _apply_degrade_actions(
    *,
    catalog: DocumentCatalog,
    diagnostic: ChromaMergeDiagnostic,
    clock: Callable[[], datetime],
) -> None:
    """Mark catalog rows DEGRADED for planned degrade actions (no vector writes)."""
    documents = {
        (str(doc.reference.source_type), doc.reference.source_id): doc
        for doc in catalog.all()
    }
    for report in diagnostic.sources:
        if report.action not in _DEGRADE_ACTIONS:
            continue
        document = documents.get(_source_key(report.source_type, report.source_id))
        if document is None:
            continue
        _mark_catalog_degraded(
            catalog, document, reason=report.reason, clock=clock
        )


def _classify_published_workspace_sources(
    settings: Settings,
    *,
    owner: str,
    target: Path,
    collection: str,
) -> ChromaMergeDiagnostic:
    """Degrade-only classification after stage→publish of a full legacy copy (#574).

    The published workspace store is the sole inventory. Incomplete catalog
    versus store cardinality (and fingerprint-incompatible true-legacy rows)
    become ``DEGRADED`` so READY + sealed layout cannot claim false health.
    """
    from composition.container import build_document_catalog
    from datetime import UTC, datetime

    catalog = build_document_catalog(settings, workspace_id=owner)
    profile, fingerprints, embedding_profiles = _resolve_merge_proof_context(
        settings, workspace_id=owner, catalog=catalog
    )
    workspace_store = ChromaVectorStore(
        ChromaSettings(persist_path=target, collection=collection)
    )
    chunks = inventory_stored_vector_records(workspace_store)
    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id=owner,
        catalog=catalog,
        legacy_chunks=chunks,
        workspace_chunks=chunks,
        current_embedding_profile=profile,
        acceptable_processing_fingerprints=fingerprints,
        acceptable_embedding_profiles=embedding_profiles,
    )
    _apply_degrade_actions(
        catalog=catalog,
        diagnostic=diagnostic,
        clock=lambda: datetime.now(tz=UTC),
    )
    return diagnostic


def _merge_legacy_into_existing_workspace(
    settings: Settings,
    *,
    owner: str,
    root: Path,
    target: Path,
    collection: str,
    marker: Path,
) -> ChromaMigrateResult:
    """Whole-source merge when workspace dir already exists beside legacy (#574)."""
    (
        catalog,
        legacy_chunks,
        workspace_chunks,
        profile,
        fingerprints,
        embedding_profiles,
        legacy_store,
        workspace_store,
    ) = _open_merge_inventories(
        settings,
        owner=owner,
        root=root,
        target=target,
        collection=collection,
    )
    if legacy_store is None or workspace_store is None:
        raise ChromaMigrateError(
            "merge requires both legacy root and workspace store inventories"
        )

    def load_legacy(ids: Sequence[str]) -> Sequence[EmbeddedChunk]:
        return legacy_store.get_embedded_by_ids(ids)

    def upsert(embedded: Sequence[EmbeddedChunk]) -> None:
        workspace_store.upsert(list(embedded))

    from datetime import UTC, datetime

    def clock() -> datetime:
        return datetime.now(tz=UTC)

    diagnostic = execute_chroma_workspace_merge(
        owner_workspace_id=owner,
        catalog=catalog,
        legacy_chunks=legacy_chunks,
        workspace_chunks=workspace_chunks,
        current_embedding_profile=profile,
        load_legacy_embedded=load_legacy,
        upsert_workspace=upsert,
        clock=clock,
        workspace_record_ids=lambda: {
            row[0] for row in workspace_store.list_stored_identities()
        },
        acceptable_processing_fingerprints=fingerprints,
        acceptable_embedding_profiles=embedding_profiles,
    )
    final_count = workspace_store.count()
    if not should_write_layout_marker(
        diagnostic,
        legacy_vector_count=len(legacy_chunks),
        workspace_vector_count=final_count,
    ):
        raise ChromaMigrateError(
            "merge completed but layout marker was refused: catalog empty while "
            "legacy vectors remain, or sources were left unclassified"
        )
    fingerprint = _legacy_root_fingerprint(root, collection)
    _write_layout_marker(marker, owner=owner, legacy_fingerprint=fingerprint)
    return ChromaMigrateResult(
        owner_workspace_id=owner,
        published_path=target,
        chunk_count=final_count,
        already_published=False,
        diagnostic=diagnostic,
    )


def _legacy_root_fingerprint(root: Path, collection: str) -> str | None:
    """Fingerprint unscoped root via read-only SQLite (no Chroma open).

    Opening Chroma's PersistentClient writes the vendor DB and bumps mtime, so
    a fingerprint that includes mtime or that opens Chroma self-invalidates on
    every oneshot. Size + embedding count/max seq stay stable across restarts.
    """
    import sqlite3

    db = root / "chroma.sqlite3"
    if not db.is_file():
        return None
    st = db.stat()
    count = -1
    max_seq = ""
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as connection:
            row = connection.execute(
                """
                SELECT COUNT(e.id), MAX(e.seq_id)
                FROM embeddings e
                JOIN segments s ON e.segment_id = s.id
                JOIN collections c ON s.collection = c.id
                WHERE c.name = ?
                """,
                (collection,),
            ).fetchone()
            if row is None:
                count, max_seq_raw = 0, None
            else:
                count, max_seq_raw = int(row[0]), row[1]
            if max_seq_raw is None:
                max_seq = ""
            elif isinstance(max_seq_raw, (bytes, memoryview)):
                max_seq = bytes(max_seq_raw).hex()
            else:
                max_seq = str(max_seq_raw)
    except Exception:
        count = -1
        max_seq = ""
    return f"size={st.st_size};count={count};max_seq={max_seq}"


def _read_layout_marker(marker: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in marker.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def _write_layout_marker(
    marker: Path, *, owner: str, legacy_fingerprint: str | None
) -> None:
    lines = [f"owner={owner}"]
    if legacy_fingerprint is not None:
        lines.append(f"legacy_fingerprint={legacy_fingerprint}")
    marker.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _assert_legacy_fingerprint_unchanged(
    *,
    marker: Path,
    root: Path,
    collection: str,
) -> None:
    """Fail closed when the unscoped root changed after layout publish."""
    recorded = _read_layout_marker(marker).get("legacy_fingerprint")
    current = _legacy_root_fingerprint(root, collection)
    if recorded is None:
        if current is None:
            return
        # Pre-fingerprint markers: refuse rather than stamp a post-rollback root.
        raise ChromaMigrateError(
            "legacy Chroma root is still present but the layout marker has no "
            "legacy_fingerprint; refusing already_published after a possible "
            "rollback window"
        )
    if current is None:
        return
    if current != recorded:
        raise ChromaMigrateError(
            "legacy Chroma root changed after workspace layout publish "
            "(likely a rollback window wrote to the unscoped root); "
            "refusing already_published"
        )


def migrate_chroma_workspace(
    settings: Settings,
    *,
    claimed_owner: str,
) -> ChromaMigrateResult:
    """Stage → verify → publish legacy root into the owning workspace directory."""
    owner = verify_historical_ownership(
        settings=settings, claimed_owner=claimed_owner
    )
    root = settings.chroma.persist_path.resolve()
    collection = settings.chroma.collection
    target = workspace_chroma_persist_path(root, owner)
    marker = root / LAYOUT_MARKER

    if marker.exists():
        if not target.exists() or not any(target.iterdir()):
            raise ChromaMigrateError(
                "workspace layout marker exists but the published workspace store "
                "is missing or empty"
            )
        _assert_legacy_fingerprint_unchanged(
            marker=marker, root=root, collection=collection
        )
        count = _verify_staged_store(target, collection)
        return ChromaMigrateResult(
            owner_workspace_id=owner,
            published_path=target,
            chunk_count=count,
            already_published=True,
        )

    # Decide "already published" from the layout marker above. A non-empty
    # target alone is not enough: opening the workspace store before migrate
    # creates vendor files with zero chunks and must not write the marker.
    legacy_present = is_legacy_unscoped_root(root)
    if target.exists() and any(target.iterdir()):
        count = _verify_staged_store(target, collection)
        if not legacy_present:
            _write_layout_marker(
                marker,
                owner=owner,
                legacy_fingerprint=_legacy_root_fingerprint(root, collection),
            )
            return ChromaMigrateResult(
                owner_workspace_id=owner,
                published_path=target,
                chunk_count=count,
                already_published=True,
            )
        # Empty or nonempty workspace beside legacy: whole-source proven merge.
        return _merge_legacy_into_existing_workspace(
            settings,
            owner=owner,
            root=root,
            target=target,
            collection=collection,
            marker=marker,
        )

    if not legacy_present:
        # Idempotent noop for fresh installs and Compose oneshot (#448/#486).
        return ChromaMigrateResult(
            owner_workspace_id=owner,
            published_path=target,
            chunk_count=0,
            skipped_no_legacy=True,
        )

    fingerprint = _legacy_root_fingerprint(root, collection)
    staging_root = root / STAGING_DIRNAME
    dir_name = workspace_chroma_dir_name(owner)
    staged = staging_root / dir_name
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True, exist_ok=True)

    staged.mkdir(parents=True, exist_ok=True)
    for child in root.iterdir():
        if child.name in {STAGING_DIRNAME, LAYOUT_MARKER, dir_name}:
            continue
        if child.name.startswith(".migrate-"):
            continue
        dest = staged / child.name
        if child.is_dir():
            shutil.copytree(child, dest)
        else:
            shutil.copy2(child, dest)

    try:
        chunk_count = _verify_staged_store(staged, collection)
    except Exception as error:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise ChromaMigrateError(
            f"staged Chroma failed verification: {error}"
        ) from error

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    staged.rename(target)
    shutil.rmtree(staging_root, ignore_errors=True)
    diagnostic = _classify_published_workspace_sources(
        settings,
        owner=owner,
        target=target,
        collection=collection,
    )
    # Full tree copy already landed; refuse the marker only when catalog rows
    # remain unclassified (merge-style empty-catalog gate does not apply — there
    # are no READY rows to mis-seal when the catalog is empty).
    if any(row.action not in _TERMINAL_MERGE_ACTIONS for row in diagnostic.sources):
        raise ChromaMigrateError(
            "stage→publish completed but sources were left unclassified; "
            "refusing layout marker"
        )
    _write_layout_marker(
        marker, owner=owner, legacy_fingerprint=fingerprint
    )
    return ChromaMigrateResult(
        owner_workspace_id=owner,
        published_path=target,
        chunk_count=chunk_count,
        already_published=False,
        diagnostic=diagnostic,
    )


def workspace_scoped_rebuild_hint(workspace_id: str) -> str:
    """Operator guidance when ownership cannot be verified."""
    return (
        f"Ownership unverified for workspace {workspace_id!r}. "
        "Do not migrate. Create an empty workspace Chroma directory, clear that "
        "workspace's READY catalog rows if needed, then re-ingest/re-sync/"
        "re-upload for that workspace only."
    )


def workspace_store_conflict_hint(workspace_id: str) -> str:
    """Operator guidance when empty workspace + legacy needs merge (#574)."""
    return (
        f"Ownership for workspace {workspace_id!r} was verified. An empty "
        "workspace-scoped Chroma directory beside legacy root data is merged "
        "automatically by migrate (use --dry-run first). Stop API/MCP/sync "
        "during execute. Sources marked DEGRADED need re-sync/reindex; do not "
        "delete the workspace directory."
    )


def workspace_store_nonempty_conflict_hint(workspace_id: str) -> str:
    """Operator guidance when nonempty workspace + legacy needs merge (#574)."""
    return (
        f"Ownership for workspace {workspace_id!r} was verified. A nonempty "
        "workspace-scoped Chroma directory beside legacy root data is merged "
        "automatically by migrate (use --dry-run first). Do not delete that "
        "directory. Stop API/MCP/sync during execute. Collision / unproven / "
        "incompatible sources stay DEGRADED and need re-sync/reindex."
    )


def legacy_root_changed_hint(workspace_id: str) -> str:
    """Operator guidance when a rollback window mutated the unscoped root."""
    return (
        f"Workspace {workspace_id!r} layout was already published, but the "
        "unscoped Chroma root under CHROMA_PERSIST_PATH changed afterward "
        "(typical after rolling back to a pre-#448 image that writes the "
        "legacy root). Do not treat already_published as success. Stop "
        "API/MCP/sync, merge any new legacy-root documents into the "
        "workspace-scoped store (or clear those READY catalog rows and "
        "re-ingest), refresh the layout marker fingerprint only after both "
        "trees match, then rerun migrate."
    )


def is_ownership_migrate_error(message: str) -> bool:
    """Return True when *message* is an ownership-verification failure."""
    text = message.casefold()
    return (
        "ownership cannot be verified" in text
        or "document_catalog_workspace_id is required to verify historical ownership"
        in text
        or "document_catalog_workspace_id invalid" in text
        or "invalid --owner:" in text
    )


__all__ = (
    "ChromaMergeDiagnostic",
    "ChromaMigrateError",
    "ChromaMigrateResult",
    "LAYOUT_MARKER",
    "MERGE_ACTION_ALREADY_DEGRADED",
    "MERGE_ACTION_ALREADY_HEALTHY",
    "MERGE_ACTION_COPY_MISSING",
    "MERGE_ACTION_DEGRADE_COLLISION",
    "MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE",
    "MERGE_ACTION_DEGRADE_MISSING_LEGACY",
    "MERGE_ACTION_DEGRADE_UNPROVEN",
    "STAGING_DIRNAME",
    "SourceMergeReport",
    "StoredVectorRecord",
    "diagnose_chroma_workspace_merge",
    "execute_chroma_workspace_merge",
    "format_merge_diagnostic",
    "inventory_stored_vector_records",
    "is_legacy_unscoped_root",
    "is_ownership_migrate_error",
    "legacy_root_changed_hint",
    "migrate_chroma_workspace",
    "plan_chroma_workspace_merge",
    "should_write_layout_marker",
    "verify_historical_ownership",
    "workspace_scoped_rebuild_hint",
    "workspace_store_conflict_hint",
    "workspace_store_nonempty_conflict_hint",
)
