"""Chroma implementation of the `VectorStore` port. Verified against chromadb 1.5.9."""

import hashlib
import json
import logging
import re
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite
from pathlib import Path

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaClientSettings
from chromadb.errors import ChromaError

from domain.errors import DomainValidationError, VectorStoreError
from domain.knowledge import (
    ChunkPage,
    DocumentChunk,
    EmbeddedChunk,
    ScoredChunk,
    SourceMetadata,
    SourceReference,
    Vector,
    chunk_content_sha256,
)
from infrastructure.config import ChromaSettings

_logger = logging.getLogger(__name__)

_COSINE = "cosine"
_MIN_NAME_LENGTH = 3
_MAX_NAME_LENGTH = 63
_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*[a-zA-Z0-9]")
_IPV4_PATTERN = re.compile(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}")

# Process-wide LRU of ordered source ids for paged ``list_source_chunks``.
# Invalidated on upsert / delete_source / reindex_filter_metadata.
_ORDERED_IDS_CACHE_MAX = 128
_OrderedIdsCacheKey = tuple[str, str, str, str]
_ordered_ids_cache: OrderedDict[_OrderedIdsCacheKey, tuple[str, ...]] = OrderedDict()


def _ordered_ids_cache_key(
    persist_path: Path | str,
    collection: str,
    reference: SourceReference,
) -> _OrderedIdsCacheKey:
    """Build the process-wide cache key for one source's ordered ids."""
    return (
        str(persist_path),
        collection,
        str(reference.source_type),
        reference.source_id,
    )


def _ordered_ids_cache_get(key: _OrderedIdsCacheKey) -> tuple[str, ...] | None:
    """Return cached ordered ids, marking the key as most-recently used."""
    ordered = _ordered_ids_cache.get(key)
    if ordered is None:
        return None
    _ordered_ids_cache.move_to_end(key)
    return ordered


def _ordered_ids_cache_put(
    key: _OrderedIdsCacheKey, ordered_ids: Sequence[str]
) -> None:
    """Store ordered ids, evicting the oldest entry when over capacity."""
    _ordered_ids_cache[key] = tuple(ordered_ids)
    _ordered_ids_cache.move_to_end(key)
    while len(_ordered_ids_cache) > _ORDERED_IDS_CACHE_MAX:
        _ordered_ids_cache.popitem(last=False)


def _ordered_ids_cache_invalidate(key: _OrderedIdsCacheKey | None = None) -> None:
    """Drop one cache entry, or clear the entire process-wide cache."""
    if key is None:
        _ordered_ids_cache.clear()
        return
    _ordered_ids_cache.pop(key, None)

# Bumping this re-derives every record ID at once, orphaning the entire existing
# collection. That is now reconcilable: `delete_source` scopes removal by the
# stored metadata rather than by derived ID, so a full re-ingest of every source
# converges the store onto the new scheme.
_ID_SCHEME_VERSION = 1

# Scalar metadata keys the adapter owns. Caller `SourceMetadata.extra` keys never
# land in this namespace: the whole mapping travels as one JSON envelope under
# `_KEY_EXTRA_JSON` (the sole decode source), and each entry is *also* promoted
# under `_EXTRA_KEY_PREFIX` so metadata filters can use Chroma `where` without
# shadowing owned scalars (a caller key named "title" becomes "x:title").
#
# Records written before this promotion carry only `extra_json`. Filtered search
# against them returns zero hits until `reindex_filter_metadata` (or a full
# re-ingest that rewrites through `upsert`) promotes those keys — the same
# recoverability model as bumping `_ID_SCHEME_VERSION` above.
_KEY_SOURCE_ID = "source_id"
_KEY_SOURCE_TYPE = "source_type"
_KEY_CHUNK_INDEX = "chunk_index"
_KEY_TITLE = "title"
_KEY_PROVIDER = "provider"
_KEY_CONTENT_FORMAT = "content_format"
_KEY_CREATED_AT = "created_at"
_KEY_UPDATED_AT = "updated_at"
_KEY_EXTRA_JSON = "extra_json"
_KEY_CHUNK_SHA256 = "chunk_sha256"
_KEY_EMBEDDING_PROFILE = "embedding_profile"
_EXTRA_KEY_PREFIX = "x:"
# Chroma `$in` lists are bounded by SQLite variable limits; keep batches modest.
_FIND_EMBEDDINGS_BATCH_SIZE = 200
# Stay well below SQLite's default variable limit (32766) even when Chroma
# binds one parameter per returned id during collection.get().
_LIST_EMBEDDED_PAGE_SIZE = 500
# BM25 search uses text, metadata, and identity. Hydrate therefore omits
# stored embeddings and attaches this non-empty placeholder instead.
_LEXICAL_PLACEHOLDER_VECTOR: Vector = (0.0,)
# Ingest replaces a document with delete-then-upsert under the same ids. A
# hydrate batch that lands in that window can miss the ids even though they
# are present again by the existence check. Retry a small fixed number of
# times before treating a still-present omission as corruption.
_LIST_EMBEDDED_MISSING_RETRY_ATTEMPTS = 3


class ChromaStoreError(VectorStoreError):
    """Raised when the Chroma adapter cannot honor the VectorStore contract."""


@dataclass(frozen=True, slots=True)
class _RecordSnapshot:
    """Exact Chroma rows captured before a destructive replace."""

    ids: tuple[str, ...]
    embeddings: tuple[tuple[float, ...], ...]
    documents: tuple[str, ...]
    metadatas: tuple[dict[str, str | int], ...]


def _empty_snapshot() -> _RecordSnapshot:
    return _RecordSnapshot((), (), (), ())


def _snapshot_records(collection: Collection, ids: Sequence[str]) -> _RecordSnapshot:
    """Load existing rows for ``ids`` before any delete. Missing IDs are omitted."""
    if not ids:
        return _empty_snapshot()
    try:
        result = collection.get(
            ids=list(ids),
            include=["metadatas", "documents", "embeddings"],
        )
    except (ChromaError, ValueError) as exc:
        raise ChromaStoreError(
            f"could not snapshot {len(ids)} record(s) in collection "
            f"{collection.name!r} before replace: {exc}"
        ) from exc
    found_ids = tuple(result.get("ids") or ())
    if not found_ids:
        return _empty_snapshot()
    documents = result.get("documents") or []
    metadatas = result.get("metadatas") or []
    embeddings = result.get("embeddings")
    if embeddings is None:
        raise ChromaStoreError(
            f"collection {collection.name!r}: snapshot requires stored embeddings, "
            "but none were returned"
        )
    if not (
        len(documents) == len(found_ids)
        and len(metadatas) == len(found_ids)
        and len(embeddings) == len(found_ids)
    ):
        raise ChromaStoreError(
            f"collection {collection.name!r}: snapshot get() returned mismatched "
            f"lengths ids={len(found_ids)} documents={len(documents)} "
            f"metadatas={len(metadatas)} embeddings={len(embeddings)}"
        )
    return _RecordSnapshot(
        ids=found_ids,
        embeddings=tuple(tuple(float(v) for v in row) for row in embeddings),
        documents=tuple(str(doc) for doc in documents),
        metadatas=tuple(dict(meta or {}) for meta in metadatas),
    )


def _restore_snapshot(collection: Collection, snapshot: _RecordSnapshot) -> None:
    """Re-insert an exact pre-delete snapshot via ``add``."""
    if not snapshot.ids:
        return
    collection.add(
        ids=list(snapshot.ids),
        embeddings=[list(row) for row in snapshot.embeddings],
        documents=list(snapshot.documents),
        metadatas=[dict(meta) for meta in snapshot.metadatas],
    )


def _delete_then_write(
    collection: Collection,
    *,
    ids: Sequence[str],
    snapshot: _RecordSnapshot,
    write: Callable[[], None],
    failure_message: str,
) -> None:
    """Delete ``ids``, run ``write``, restore ``snapshot`` if ``write`` fails.

    Validation and snapshot creation must happen before this is called. On write
    failure, every target ID is deleted again before snapshot restore so a
    partial primary write cannot leave rows that conflict with ``add`` or keep
    newly introduced IDs. If cleanup or restoration also fails, the raised
    ``ChromaStoreError`` reports both failures and chains the primary exception.
    """
    try:
        collection.delete(ids=list(ids))
        write()
    except (ChromaError, ValueError) as exc:
        try:
            collection.delete(ids=list(ids))
            _restore_snapshot(collection, snapshot)
        except (ChromaError, ValueError, RuntimeError, OSError) as restore_exc:
            raise ChromaStoreError(
                f"{failure_message}: {exc}; recovery also failed: {restore_exc}"
            ) from exc
        raise ChromaStoreError(f"{failure_message}: {exc}") from exc


def _client_settings() -> ChromaClientSettings:
    """Client settings, identical on every construction for a given path.

    chromadb 1.5.9 caches its client system per path and raises
    `ValueError: An instance of Chroma already exists for <path> with different
    settings` when a second client on the same path disagrees.
    Repeated client construction on the same path within one long-lived process
    depends on this staying deterministic (§4.4), so it must
    never be derived from mutable state.
    """
    return ChromaClientSettings(anonymized_telemetry=False)


def _canonical_json(payload: object) -> str:
    """Byte-stable JSON: identical output for identical input, every run."""
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _derive_id(chunk: DocumentChunk) -> str:
    """Collision-safe record ID derived from the chunk's identity.

    Hashing a canonical JSON object rather than joining fields with a delimiter
    means a `source_id` containing that delimiter cannot forge another chunk's
    identity: field boundaries are carried by the JSON structure, not by a
    separator character that can appear inside a value.

    The identity fields are also stored in metadata (§6). Decoding reads them
    from there and never attempts to reverse this hash.
    """
    payload = {
        "scheme": _ID_SCHEME_VERSION,
        "source_type": str(chunk.metadata.reference.source_type),
        "source_id": chunk.metadata.reference.source_id,
        "chunk_index": chunk.index,
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _describe(chunk: DocumentChunk) -> str:
    """Human-readable chunk identity for error messages."""
    reference = chunk.metadata.reference
    return f"{reference.source_type}:{reference.source_id}#{chunk.index}"


def _encode_extra(extra: Mapping[str, str], where: str) -> str:
    """Serialize the whole `extra` mapping as one canonical JSON envelope.

    `SourceMetadata.extra` is annotated `Mapping[str, str]` and the established
    convention is that callers pre-serialize nested data themselves, so string
    values round-trip exactly — including a value that is itself a JSON
    document. `SourceMetadata.__post_init__` validates only `reference`, so the
    annotation is unenforced at runtime; the guards below are defensive, and
    exist so a violating caller gets a contextual error rather than a silent
    `str()` coercion.
    """
    if not isinstance(extra, Mapping):
        raise ChromaStoreError(
            f"{where}: metadata.extra must be a mapping, got {extra!r}"
        )
    for key in extra:
        if not isinstance(key, str):
            raise ChromaStoreError(
                f"{where}: metadata.extra keys must be strings, got {key!r}"
            )
    try:
        return _canonical_json(dict(extra))
    except (TypeError, ValueError) as exc:
        raise ChromaStoreError(
            f"{where}: metadata.extra is not JSON-serializable: {exc}"
        ) from exc


def _promote_extra_key(key: str) -> str:
    """Map a caller `extra` key into the filterable scalar namespace."""
    return f"{_EXTRA_KEY_PREFIX}{key}"


def _source_where(reference: SourceReference) -> dict[str, object]:
    """Exact-match filter for one complete source (delete + list share this)."""
    return {
        "$and": [
            {_KEY_SOURCE_ID: reference.source_id},
            {_KEY_SOURCE_TYPE: str(reference.source_type)},
        ]
    }


def _require_mapping(metadata: object, record_id: str) -> Mapping[str, object]:
    """Require persisted metadata to be a mapping."""
    if not isinstance(metadata, Mapping):
        raise ChromaStoreError(
            f"record {record_id}: metadata must be a mapping, got {metadata!r}"
        )
    return metadata


def _chunk_index_value(mapping: Mapping[str, object], record_id: str) -> int:
    """Require a valid ``chunk_index`` on an already-narrowed metadata mapping."""
    index = mapping.get(_KEY_CHUNK_INDEX)
    if isinstance(index, bool) or not isinstance(index, int):
        raise ChromaStoreError(
            f"record {record_id}: {_KEY_CHUNK_INDEX} must be an integer, got {index!r}"
        )
    if index < 0:
        raise ChromaStoreError(
            f"record {record_id}: {_KEY_CHUNK_INDEX} must be a non-negative "
            f"integer, got {index}"
        )
    return index


def _chunk_index_from_metadata(metadata: object, record_id: str) -> int:
    """Require a valid ``chunk_index``; fail fast on corrupt rows."""
    return _chunk_index_value(_require_mapping(metadata, record_id), record_id)


def _encode_metadata(
    chunk: DocumentChunk,
    *,
    embedding_profile: str | None = None,
    chunk_sha256: str | None = None,
) -> dict[str, str | int]:
    """Flatten a chunk's provenance into Chroma's scalar metadata namespace.

    Optional fields are omitted rather than written as None, because Chroma
    rejects None metadata values. `SourceMetadata.__post_init__` does not check
    `title`, `provider`, or `content_format`, so the adapter validates them here
    rather than trusting the domain to have done it.

    Each `extra` entry is duplicated under `_EXTRA_KEY_PREFIX` for filterable
    `where` clauses; decode still rebuilds `extra` only from `_KEY_EXTRA_JSON`.
    List paging sorts by ``chunk_index`` (the authoritative order key).

    When ``embedding_profile`` is set, also store ``chunk_sha256`` (computed from
    ``chunk.content`` unless an explicit preserved value is passed) and the
    profile for embedding reuse (#382). Legacy rows omit both keys.
    """
    where = _describe(chunk)
    metadata = chunk.metadata
    encoded: dict[str, str | int] = {
        _KEY_SOURCE_ID: metadata.reference.source_id,
        _KEY_SOURCE_TYPE: str(metadata.reference.source_type),
        _KEY_CHUNK_INDEX: chunk.index,
        _KEY_EXTRA_JSON: _encode_extra(metadata.extra, where),
    }
    if embedding_profile is not None:
        if not isinstance(embedding_profile, str) or not embedding_profile.strip():
            raise ChromaStoreError(
                f"{where}: embedding_profile must be a non-empty string, "
                f"got {embedding_profile!r}"
            )
        encoded[_KEY_EMBEDDING_PROFILE] = embedding_profile
        if chunk_sha256 is None:
            chunk_sha256 = chunk_content_sha256(chunk.content)
        if not isinstance(chunk_sha256, str) or not chunk_sha256.strip():
            raise ChromaStoreError(
                f"{where}: chunk_sha256 must be a non-empty string, "
                f"got {chunk_sha256!r}"
            )
        encoded[_KEY_CHUNK_SHA256] = chunk_sha256
    for key, value in (
        (_KEY_TITLE, metadata.title),
        (_KEY_PROVIDER, metadata.provider),
        (_KEY_CONTENT_FORMAT, metadata.content_format),
    ):
        if value is None:
            continue
        if not isinstance(value, str):
            raise ChromaStoreError(
                f"{where}: metadata.{key} must be a string, got {value!r}"
            )
        encoded[key] = value
    for key, value in (
        (_KEY_CREATED_AT, metadata.created_at),
        (_KEY_UPDATED_AT, metadata.updated_at),
    ):
        if value is None:
            continue
        if not isinstance(value, datetime):
            raise ChromaStoreError(
                f"{where}: metadata.{key} must be a datetime, got {value!r}"
            )
        if value.tzinfo is None:
            raise ChromaStoreError(
                f"{where}: metadata.{key} must be timezone-aware"
            )
        encoded[key] = value.isoformat()
    for key, value in metadata.extra.items():
        if not isinstance(key, str):
            raise ChromaStoreError(
                f"{where}: metadata.extra keys must be strings, got {key!r}"
            )
        if not isinstance(value, str):
            raise ChromaStoreError(
                f"{where}: metadata.extra[{key!r}] must be a string, got {value!r}"
            )
        encoded[_promote_extra_key(key)] = value
    return encoded


def _where_from_metadata_filters(
    metadata_filters: Mapping[str, str] | None,
) -> Mapping[str, object] | None:
    """Build a Chroma `where` for exact-match AND filters over promoted `extra`.

    chromadb 1.5.9 rejects a single-clause `$and`, so one filter becomes a bare
    equality clause and two or more become `$and`. ``None`` / ``{}`` mean no
    `where`. Filters address `SourceMetadata.extra` only.
    """
    if metadata_filters is None:
        return None
    if not isinstance(metadata_filters, Mapping):
        raise ChromaStoreError(
            f"metadata_filters must be a mapping, got {metadata_filters!r}"
        )
    if not metadata_filters:
        return None
    clauses: list[dict[str, str]] = []
    for key, value in metadata_filters.items():
        if not isinstance(key, str):
            raise ChromaStoreError(
                f"metadata_filters keys must be strings, got {key!r}"
            )
        if not isinstance(value, str):
            raise ChromaStoreError(
                f"metadata_filters values must be strings, got {value!r}"
            )
        clauses.append({_promote_extra_key(key): value})
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _decode_extra(raw: object, record_id: str) -> Mapping[str, str]:
    """Rebuild the `extra` mapping from its JSON envelope.

    A missing envelope means an empty mapping. Anything present but unparseable,
    or parsing to something other than an object, is corrupt persisted data and
    must not be silently downgraded to an empty default.
    """
    if raw is None:
        return {}
    if not isinstance(raw, str):
        raise ChromaStoreError(
            f"record {record_id}: {_KEY_EXTRA_JSON} must be a string, got {raw!r}"
        )
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ChromaStoreError(
            f"record {record_id}: {_KEY_EXTRA_JSON} is not valid JSON: {exc}"
        ) from exc
    if not isinstance(decoded, dict):
        raise ChromaStoreError(
            f"record {record_id}: {_KEY_EXTRA_JSON} must decode to an object, "
            f"got {decoded!r}"
        )
    for key, value in decoded.items():
        if not isinstance(value, str):
            raise ChromaStoreError(
                f"record {record_id}: {_KEY_EXTRA_JSON}[{key!r}] must be a string, "
                f"got {value!r}"
            )
    return decoded


def _require_str(metadata: Mapping[str, object], key: str, record_id: str) -> str:
    """Read a required non-blank scalar field."""
    value = metadata.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ChromaStoreError(
            f"record {record_id}: {key} must be a non-empty string, got {value!r}"
        )
    return value


def _decode_optional_str(
    metadata: Mapping[str, object], key: str, record_id: str
) -> str | None:
    """Read an optional scalar field; absent or None both mean None.

    `SourceMetadata.__post_init__` validates only `reference`, so a corrupt
    persisted value here would otherwise reach the domain unchecked (§7).
    """
    value = metadata.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ChromaStoreError(
            f"record {record_id}: {key} must be a string, got {value!r}"
        )
    return value


def _decode_optional_datetime(
    metadata: Mapping[str, object], key: str, record_id: str
) -> datetime | None:
    """Read an optional ISO timestamp; absent means None (legacy rows)."""
    value = metadata.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ChromaStoreError(
            f"record {record_id}: {key} must be a string, got {value!r}"
        )
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ChromaStoreError(
            f"record {record_id}: {key} must be an ISO datetime, got {value!r}"
        ) from exc
    if parsed.tzinfo is None:
        raise ChromaStoreError(
            f"record {record_id}: {key} must be timezone-aware, got {value!r}"
        )
    return parsed


def _decode_chunk(record_id: str, document: object, metadata: object) -> DocumentChunk:
    """Rebuild a DocumentChunk from one persisted record.

    Built in the order SourceReference -> SourceMetadata -> DocumentChunk so each
    domain type's own validation runs on the way out. That is a weaker guard than
    it looks, since SourceMetadata checks only `reference`; the optional fields
    and `extra` are therefore validated here. Every failure — vendor, stdlib, or
    domain — leaves this function as a ChromaStoreError naming the record.
    """
    metadata = _require_mapping(metadata, record_id)
    if not isinstance(document, str):
        raise ChromaStoreError(
            f"record {record_id}: document must be a string, got {document!r}"
        )
    raw_type = _require_str(metadata, _KEY_SOURCE_TYPE, record_id)
    index = _chunk_index_value(metadata, record_id)
    try:
        return DocumentChunk(
            metadata=SourceMetadata(
                reference=SourceReference(
                    source_id=_require_str(metadata, _KEY_SOURCE_ID, record_id),
                    source_type=raw_type,
                ),
                title=_decode_optional_str(metadata, _KEY_TITLE, record_id),
                provider=_decode_optional_str(metadata, _KEY_PROVIDER, record_id),
                content_format=_decode_optional_str(
                    metadata, _KEY_CONTENT_FORMAT, record_id
                ),
                created_at=_decode_optional_datetime(
                    metadata, _KEY_CREATED_AT, record_id
                ),
                updated_at=_decode_optional_datetime(
                    metadata, _KEY_UPDATED_AT, record_id
                ),
                extra=_decode_extra(metadata.get(_KEY_EXTRA_JSON), record_id),
            ),
            index=index,
            content=document,
        )
    except DomainValidationError as exc:
        raise ChromaStoreError(f"record {record_id}: {exc}") from exc


def _ordered_ids_from_metadata_rows(
    ids: Sequence[str],
    metadatas: Sequence[object],
    reference: SourceReference,
) -> list[str]:
    """Sort source row ids by ``(chunk_index, record_id)``; skip corrupt rows."""
    indexed: list[tuple[str, int]] = []
    for record_id, metadata in zip(ids, metadatas, strict=True):
        try:
            indexed.append(
                (record_id, _chunk_index_from_metadata(metadata, record_id))
            )
        except ChromaStoreError:
            _logger.warning(
                "skipping corrupt list row %s in source %s:%s",
                record_id,
                reference.source_type,
                reference.source_id,
            )
    return [
        record_id
        for record_id, _ in sorted(indexed, key=lambda pair: (pair[1], pair[0]))
    ]


def _chunks_page_from_rows(
    *,
    page_ids: Sequence[str],
    row_ids: Sequence[str],
    documents: Sequence[object],
    metadatas: Sequence[object],
    reference: SourceReference,
    has_more: bool,
) -> ChunkPage:
    """Decode hydrate rows into a ``ChunkPage`` in ``page_ids`` order.

    Corrupt decode rows are skipped (and logged). Ids in ``page_ids`` that are
    absent from the hydrate rows are omitted and logged.
    """
    by_id: dict[str, DocumentChunk] = {}
    for record_id, document, metadata in zip(
        row_ids, documents, metadatas, strict=True
    ):
        try:
            by_id[record_id] = _decode_chunk(record_id, document, metadata)
        except ChromaStoreError:
            _logger.warning(
                "skipping corrupt hydrate row %s in source %s:%s",
                record_id,
                reference.source_type,
                reference.source_id,
            )
    missing = [record_id for record_id in page_ids if record_id not in by_id]
    if missing:
        _logger.warning(
            "list_source_chunks dropped %s id(s) missing from hydrate for "
            "source %s:%s: %s",
            len(missing),
            reference.source_type,
            reference.source_id,
            missing,
        )
    return ChunkPage(
        chunks=tuple(
            by_id[record_id] for record_id in page_ids if record_id in by_id
        ),
        has_more=has_more,
    )


def _decode_scored_chunk(
    record_id: str, document: object, metadata: object, distance: object
) -> ScoredChunk:
    """Pair a decoded chunk with its cosine similarity.

    Chroma cosine distance lies in [0.0, 2.0], so `1.0 - distance` lies in
    [-1.0, 1.0]. Negative scores are legitimate for opposing vectors and are
    never clamped (§9). A non-finite distance fails ScoredChunk's own validation
    and surfaces as a ChromaStoreError.
    """
    if isinstance(distance, bool) or not isinstance(distance, (int, float)):
        raise ChromaStoreError(
            f"record {record_id}: distance must be a number, got {distance!r}"
        )
    chunk = _decode_chunk(record_id, document, metadata)
    try:
        return ScoredChunk(chunk=chunk, score=1.0 - float(distance))
    except DomainValidationError as exc:
        raise ChromaStoreError(f"record {record_id}: {exc}") from exc


def _validate_vector(vector: object, where: str) -> list[float]:
    """Require a non-empty, numeric, finite, boolean-free vector.

    `EmbeddedChunk` already rejects empty and non-numeric vectors, but it does
    not reject NaN or infinity — Chroma would store those happily and every
    later distance involving the record would be meaningless. Booleans are
    rejected explicitly because `bool` subclasses `int` and would otherwise
    slip through the numeric check.
    """
    if isinstance(vector, (str, bytes)) or not isinstance(vector, Sequence):
        raise ChromaStoreError(f"{where}: vector must be a sequence, got {vector!r}")
    if not vector:
        raise ChromaStoreError(f"{where}: vector must be non-empty")
    values: list[float] = []
    for position, item in enumerate(vector):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ChromaStoreError(
                f"{where}: vector[{position}] must be a number, got {item!r}"
            )
        if not isfinite(item):
            raise ChromaStoreError(
                f"{where}: vector[{position}] must be finite, got {item!r}"
            )
        values.append(float(item))
    return values


def _first_row(result: Mapping[str, object], key: str) -> list[object]:
    """Pull one query's row out of Chroma's batched result shape.

    `query` takes a list of query vectors and answers with one row per query.
    This adapter always sends exactly one, so exactly one row must come back;
    anything else means the vendor contract changed underneath us.
    """
    rows = result.get(key)
    if rows is None:
        raise ChromaStoreError(f"query result is missing {key!r}")
    if not isinstance(rows, Sequence) or len(rows) != 1:
        raise ChromaStoreError(
            f"query result {key!r} must hold exactly one row, got {rows!r}"
        )
    row = rows[0]
    if not isinstance(row, Sequence):
        raise ChromaStoreError(
            f"query result {key!r} row must be a sequence, got {row!r}"
        )
    return list(row)


def _decode_results(result: Mapping[str, object]) -> tuple[ScoredChunk, ...]:
    """Rebuild ScoredChunk values from one query's results, nearest first.

    Chroma returns parallel rows and its contract is that they align. That is
    checked rather than trusted: a length mismatch would silently pair a
    document with another record's metadata, which is worse than an error.
    """
    ids = _first_row(result, "ids")
    documents = _first_row(result, "documents")
    metadatas = _first_row(result, "metadatas")
    distances = _first_row(result, "distances")
    if len({len(ids), len(documents), len(metadatas), len(distances)}) != 1:
        raise ChromaStoreError(
            "query result rows have mismatched lengths: "
            f"ids={len(ids)}, documents={len(documents)}, "
            f"metadatas={len(metadatas)}, distances={len(distances)}"
        )
    scored: list[ScoredChunk] = []
    for record_id, document, metadata, distance in zip(
        ids, documents, metadatas, distances, strict=True
    ):
        if document is None:
            raise ChromaStoreError(f"record {record_id}: document is missing")
        if metadata is None:
            raise ChromaStoreError(f"record {record_id}: metadata is missing")
        if distance is None:
            raise ChromaStoreError(f"record {record_id}: distance is missing")
        scored.append(
            _decode_scored_chunk(str(record_id), document, metadata, distance)
        )
    return tuple(scored)


def _validate_collection_name(name: str) -> None:
    """Apply Chroma's naming rules before the vendor sees the name.

    chromadb 1.5.9 rejects names under 3 characters, names containing spaces or
    non-ASCII, names not starting and ending alphanumeric, names containing
    '..', and IPv4-looking names. It does NOT enforce the 63-character ceiling
    its own `check_index_name` docstring advertises — 128 characters is accepted
    — so the ceiling is enforced here.
    """
    if not isinstance(name, str):
        raise ChromaStoreError(f"collection name must be a string, got {name!r}")
    if not _MIN_NAME_LENGTH <= len(name) <= _MAX_NAME_LENGTH:
        raise ChromaStoreError(
            f"collection name must be {_MIN_NAME_LENGTH}-{_MAX_NAME_LENGTH} "
            f"characters, got {len(name)}: {name!r}"
        )
    if not _NAME_PATTERN.fullmatch(name):
        raise ChromaStoreError(
            "collection name must start and end with an alphanumeric character "
            "and otherwise contain only ASCII letters, digits, '.', '_' or '-', "
            f"got {name!r}"
        )
    if ".." in name:
        raise ChromaStoreError(f"collection name must not contain '..', got {name!r}")
    if _IPV4_PATTERN.fullmatch(name):
        raise ChromaStoreError(
            f"collection name must not be an IPv4 address, got {name!r}"
        )


def _require_cosine(collection: Collection, name: str) -> None:
    """Reject an existing collection built with a different distance space.

    chromadb 1.5.9 ignores the `configuration` argument when the collection
    already exists: asking for cosine against a stored l2 collection returns the
    l2 collection silently, and every score would be wrong. The stored space
    reads from `configuration_json`; `collection.metadata` is None in 1.5.9 and
    cannot be used for this.
    """
    hnsw = (collection.configuration_json or {}).get("hnsw") or {}
    space = hnsw.get("space")
    if space != _COSINE:
        raise ChromaStoreError(
            f"collection {name!r} uses distance space {space!r}, expected "
            f"{_COSINE!r}. Chroma cannot change it in place; choose a different "
            "CHROMA_COLLECTION or delete the existing store."
        )


class ChromaVectorStore:
    """Persistent Chroma adapter behind the `VectorStore` port.

    Stale chunks are reconcilable. Record IDs derive from
    `(source_type, source_id, chunk_index)`, so re-ingesting a document whose
    content now chunks into fewer pieces would leave the higher-index records
    from the previous run behind. `delete_source` removes them: a caller that
    deletes a source before upserting its replacement converges on exactly the
    new chunk set. Within a single ``upsert`` or ``reindex_filter_metadata``
    call, rows are snapshotted before delete and restored if the write fails.
    A cross-call ``delete_source`` then ``upsert`` sequence from the application
    is still not one atomic transaction.

    One writer at a time; concurrent writes from multiple processes are out of
    scope. Repeated construction on the same path within one process reopens the
    same collection, which sequential process reuse (FastAPI request handling)
    relies on.
    """

    def __init__(self, config: ChromaSettings) -> None:
        _validate_collection_name(config.collection)
        try:
            config.persist_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ChromaStoreError(
                f"could not create persistence directory {config.persist_path}: {exc}"
            ) from exc
        try:
            self._client = chromadb.PersistentClient(
                path=str(config.persist_path),
                settings=_client_settings(),
            )
            collection = self._client.get_or_create_collection(
                name=config.collection,
                configuration={"hnsw": {"space": _COSINE}},
                # 1.5.9 defaults this to a live DefaultEmbeddingFunction
                # instance, not a sentinel, so None must be passed explicitly.
                embedding_function=None,
            )
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not open Chroma collection {config.collection!r} at "
                f"{config.persist_path}: {exc}"
            ) from exc
        _require_cosine(collection, config.collection)
        self._config = config
        self._collection = collection

    def upsert(self, embedded: Sequence[EmbeddedChunk]) -> None:
        """Insert or replace embedded chunks. See `domain.ports.VectorStore`.

        The entire batch is validated and existing rows for the batch IDs are
        snapshotted before anything is deleted, so a bad item cannot leave a
        half-applied batch behind. Each identity is deleted before it is
        written: chromadb 1.5.9 *merges* metadata on `upsert`, so omitting a
        previously promoted `extra` key would otherwise leave a stale
        filterable scalar behind. If the write fails, the snapshot is restored.
        If restoration also fails, ``ChromaStoreError`` reports both failures.
        """
        if not embedded:
            return
        ids: list[str] = []
        vectors: list[list[float]] = []
        documents: list[str] = []
        metadatas: list[dict[str, str | int]] = []
        seen: dict[str, str] = {}
        dimension: int | None = None
        for batch_index, item in enumerate(embedded):
            if not isinstance(item, EmbeddedChunk):
                raise ChromaStoreError(
                    f"item {batch_index} must be an EmbeddedChunk, got {item!r}"
                )
            where = _describe(item.chunk)
            vector = _validate_vector(item.vector, where)
            if dimension is None:
                dimension = len(vector)
            elif len(vector) != dimension:
                raise ChromaStoreError(
                    f"{where}: vector has dimension {len(vector)}, but the batch "
                    f"started with dimension {dimension}"
                )
            record_id = _derive_id(item.chunk)
            if record_id in seen:
                raise ChromaStoreError(
                    f"{where}: derives the same record ID as {seen[record_id]}; a "
                    "batch must not contain two chunks with the same identity"
                )
            seen[record_id] = where
            ids.append(record_id)
            vectors.append(vector)
            documents.append(item.chunk.content)
            metadatas.append(
                _encode_metadata(
                    item.chunk,
                    embedding_profile=item.embedding_profile,
                )
            )
        snapshot = _snapshot_records(self._collection, ids)

        def write() -> None:
            self._collection.upsert(
                ids=ids,
                embeddings=vectors,
                documents=documents,
                metadatas=metadatas,
            )

        _delete_then_write(
            self._collection,
            ids=ids,
            snapshot=snapshot,
            write=write,
            failure_message=(
                f"could not write {len(ids)} record(s) to collection "
                f"{self._collection.name!r}"
            ),
        )
        for item in embedded:
            reference = item.chunk.metadata.reference
            _ordered_ids_cache_invalidate(
                _ordered_ids_cache_key(
                    self._config.persist_path,
                    self._config.collection,
                    reference,
                )
            )

    def delete_source(self, reference: SourceReference) -> None:
        """Delete one complete source. See `domain.ports.VectorStore`.

        Filters on both `source_id` and `source_type`, which `_encode_metadata`
        already writes as scalar metadata, so the same identifier under another
        source type is untouched. Hashing is never reversed to find the records;
        the filter reads the metadata the adapter stored.

        A reference matching nothing is a no-op: chromadb 1.5.9 raises only when
        *no* filter at all is supplied, so a zero-match `where` deletes nothing
        without error.

        Not atomic with the `upsert` that replaces the records. The vector index
        is derived data, and a later successful re-ingest repairs a partial
        failure.

        Raises:
            ChromaStoreError: On an invalid reference or any adapter failure.
        """
        if not isinstance(reference, SourceReference):
            raise ChromaStoreError(
                f"reference must be a SourceReference, got {reference!r}"
            )
        where = _source_where(reference)
        try:
            self._collection.delete(where=where)
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not delete source {reference.source_type}:"
                f"{reference.source_id} from collection "
                f"{self._collection.name!r}: {exc}"
            ) from exc
        _ordered_ids_cache_invalidate(
            _ordered_ids_cache_key(
                self._config.persist_path,
                self._config.collection,
                reference,
            )
        )

    def find_embeddings(
        self,
        chunk_hashes: Sequence[str],
        embedding_profile: str,
    ) -> Mapping[str, Vector]:
        """Return reusable vectors by content hash. See `domain.ports.VectorStore`."""
        if not isinstance(embedding_profile, str) or not embedding_profile.strip():
            raise ChromaStoreError(
                f"embedding_profile must be a non-empty string, got "
                f"{embedding_profile!r}"
            )
        if isinstance(chunk_hashes, (str, bytes)) or not isinstance(
            chunk_hashes, Sequence
        ):
            raise ChromaStoreError(
                f"chunk_hashes must be a sequence of strings, got {chunk_hashes!r}"
            )
        if not chunk_hashes:
            return {}
        requested: list[str] = []
        seen_hashes: set[str] = set()
        for index, value in enumerate(chunk_hashes):
            if not isinstance(value, str) or not value.strip():
                raise ChromaStoreError(
                    f"chunk_hashes[{index}] must be a non-empty string, got {value!r}"
                )
            if value not in seen_hashes:
                seen_hashes.add(value)
                requested.append(value)

        candidates: dict[str, list[tuple[float, ...]]] = {key: [] for key in requested}
        for start in range(0, len(requested), _FIND_EMBEDDINGS_BATCH_SIZE):
            batch = requested[start : start + _FIND_EMBEDDINGS_BATCH_SIZE]
            where: Mapping[str, object] = {
                "$and": [
                    {_KEY_CHUNK_SHA256: {"$in": list(batch)}},
                    {_KEY_EMBEDDING_PROFILE: embedding_profile},
                ]
            }
            try:
                result = self._collection.get(
                    where=where,
                    include=["embeddings", "documents", "metadatas"],
                )
            except (ChromaError, ValueError) as exc:
                raise ChromaStoreError(
                    f"could not look up embeddings in collection "
                    f"{self._collection.name!r}: {exc}"
                ) from exc
            ids = result.get("ids") or []
            documents = result.get("documents") or []
            metadatas = result.get("metadatas") or []
            embeddings = result.get("embeddings")
            if embeddings is None:
                embeddings = []
            if not (
                len(documents) == len(ids)
                and len(metadatas) == len(ids)
                and len(embeddings) == len(ids)
            ):
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: find_embeddings get() "
                    f"returned mismatched lengths ids={len(ids)} "
                    f"documents={len(documents)} metadatas={len(metadatas)} "
                    f"embeddings={len(embeddings)}"
                )
            for record_id, document, metadata, embedding in zip(
                ids, documents, metadatas, embeddings, strict=True
            ):
                if not isinstance(metadata, Mapping):
                    continue
                stored_hash = metadata.get(_KEY_CHUNK_SHA256)
                if not isinstance(stored_hash, str) or stored_hash not in candidates:
                    continue
                if not isinstance(document, str):
                    continue
                if chunk_content_sha256(document) != stored_hash:
                    continue
                try:
                    vector = tuple(
                        _validate_vector(list(embedding), f"record {record_id}")
                    )
                except ChromaStoreError:
                    continue
                candidates[stored_hash].append(vector)

        found: dict[str, Vector] = {}
        for digest, vectors in candidates.items():
            if not vectors:
                continue
            first = vectors[0]
            if all(item == first for item in vectors[1:]):
                found[digest] = list(first)
        return found

    def list_source_chunks(
        self,
        reference: SourceReference,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> ChunkPage:
        """Return chunks for one source. See `domain.ports.VectorStore`.

        Reads documents and metadatas only (no embeddings). Scoped by the same
        ``source_id`` + ``source_type`` filter as ``delete_source``. Paging is
        positional after sorting by ``(chunk_index, record_id)``. When
        ``limit is None``, one get loads metadatas and documents; only the
        offset page rows are decoded. Otherwise a metadata-only pass selects
        page ids (served from a process-wide LRU of ordered ids when warm),
        then a second get hydrates texts. The LRU is keyed by persist path,
        collection, and source reference, and is invalidated on upsert,
        ``delete_source``, and ``reindex_filter_metadata``. Corrupt
        ``chunk_index`` rows are skipped (and logged). Ids that vanish between
        the two reads are omitted and logged. ``has_more`` uses the ordered id
        set before hydrate drops.
        """
        if not isinstance(reference, SourceReference):
            raise ChromaStoreError(
                f"reference must be a SourceReference, got {reference!r}"
            )
        if isinstance(limit, bool) or (limit is not None and not isinstance(limit, int)):
            raise ChromaStoreError(f"limit must be an int or None, got {limit!r}")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ChromaStoreError(f"offset must be a non-negative int, got {offset!r}")
        if limit is not None and limit <= 0:
            return ChunkPage(chunks=(), has_more=False)

        def get_or_store_error(**kwargs: object) -> Mapping[str, object]:
            try:
                return self._collection.get(**kwargs)
            except (ChromaError, ValueError) as exc:
                raise ChromaStoreError(
                    f"could not list source {reference.source_type}:"
                    f"{reference.source_id} from collection "
                    f"{self._collection.name!r}: {exc}"
                ) from exc

        if limit is None:
            index_result = get_or_store_error(
                where=_source_where(reference),
                include=["metadatas", "documents"],
            )
            ids = index_result.get("ids") or []
            if not ids:
                return ChunkPage(chunks=(), has_more=False)
            metadatas = index_result.get("metadatas") or []
            documents_all = index_result.get("documents") or []
            if len(metadatas) != len(ids):
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: list_source_chunks "
                    f"get() returned mismatched lengths ids={len(ids)} "
                    f"metadatas={len(metadatas)}"
                )
            if len(documents_all) != len(ids):
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: list_source_chunks "
                    f"get() returned mismatched lengths ids={len(ids)} "
                    f"documents={len(documents_all)}"
                )
            ordered_ids = _ordered_ids_from_metadata_rows(ids, metadatas, reference)
            page_ids = ordered_ids[offset:]
            if not page_ids:
                return ChunkPage(chunks=(), has_more=False)
            by_pos = {rid: i for i, rid in enumerate(ids)}
            page_row_ids: list[str] = []
            page_docs: list[object] = []
            page_metas: list[object] = []
            for rid in page_ids:
                i = by_pos.get(rid)
                if i is None:
                    continue
                page_row_ids.append(ids[i])
                page_docs.append(documents_all[i])
                page_metas.append(metadatas[i])
            return _chunks_page_from_rows(
                page_ids=page_ids,
                row_ids=page_row_ids,
                documents=page_docs,
                metadatas=page_metas,
                reference=reference,
                has_more=False,
            )

        cache_key = _ordered_ids_cache_key(
            self._config.persist_path,
            self._config.collection,
            reference,
        )
        ordered_ids = _ordered_ids_cache_get(cache_key)
        if ordered_ids is None:
            index_result = get_or_store_error(
                where=_source_where(reference),
                include=["metadatas"],
            )
            ids = index_result.get("ids") or []
            if not ids:
                _ordered_ids_cache_put(cache_key, ())
                return ChunkPage(chunks=(), has_more=False)
            metadatas = index_result.get("metadatas") or []
            if len(metadatas) != len(ids):
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: list_source_chunks "
                    f"get() returned mismatched lengths ids={len(ids)} "
                    f"metadatas={len(metadatas)}"
                )
            ordered_ids = tuple(
                _ordered_ids_from_metadata_rows(ids, metadatas, reference)
            )
            _ordered_ids_cache_put(cache_key, ordered_ids)

        has_more = len(ordered_ids) > offset + limit
        page_ids = ordered_ids[offset : offset + limit]
        if not page_ids:
            return ChunkPage(chunks=(), has_more=False)

        result = get_or_store_error(
            ids=list(page_ids),
            include=["metadatas", "documents"],
        )
        page_result_ids = result.get("ids") or []
        documents = result.get("documents") or []
        page_metadatas = result.get("metadatas") or []
        if not (
            len(documents) == len(page_result_ids)
            and len(page_metadatas) == len(page_result_ids)
        ):
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: list_source_chunks "
                f"page hydrate returned mismatched lengths "
                f"ids={len(page_result_ids)} documents={len(documents)} "
                f"metadatas={len(page_metadatas)}"
            )
        return _chunks_page_from_rows(
            page_ids=page_ids,
            row_ids=page_result_ids,
            documents=documents,
            metadatas=page_metadatas,
            reference=reference,
            has_more=has_more,
        )

    def reindex_filter_metadata(self) -> int:
        """Rewrite every record so `SourceMetadata.extra` keys are filterable.

        Records persisted before `x:` promotion carry only `extra_json`. This
        path rebuilds metadata from the decoded domain chunk (keeping stored
        embeddings and documents) and replaces each record via delete-then-add
        so chromadb cannot merge leftover scalars. Existing rows are snapshotted
        before the first delete and restored if the write fails. Idempotent for
        collections that already carry promoted keys.

        Returns:
            The number of records rewritten.

        Raises:
            ChromaStoreError: On adapter or decode failure. If the rewrite write
                and restoration both fail, the error reports both failures.
        """
        rewritten = self._rewrite_records(
            where=None,
            rebuild=lambda chunk: chunk,
            purpose="filter-metadata reindex",
        )
        _ordered_ids_cache_invalidate()
        return rewritten

    def update_source_metadata(
        self, reference: SourceReference, metadata: SourceMetadata
    ) -> int:
        """Replace one source's metadata on every stored chunk without embedding.

        See `domain.ports.VectorStore`. Record IDs, chunk indexes, text, and
        embeddings are kept. Each record is replaced via delete-then-add from
        a fresh metadata dict, because chromadb merges metadata on update and
        would keep promoted ``x:`` keys the new metadata no longer has. Rows
        are snapshotted first and restored if the write fails.

        Raises:
            ChromaStoreError: On a reference mismatch or any adapter failure.
        """
        if not isinstance(reference, SourceReference):
            raise ChromaStoreError(
                f"reference must be a SourceReference, got {reference!r}"
            )
        if not isinstance(metadata, SourceMetadata) or metadata.reference != reference:
            raise ChromaStoreError(
                f"metadata.reference must equal reference {reference.source_type}:"
                f"{reference.source_id}"
            )
        rewritten = self._rewrite_records(
            where=_source_where(reference),
            rebuild=lambda chunk: replace(chunk, metadata=metadata),
            purpose=(
                f"source metadata update of {reference.source_type}:"
                f"{reference.source_id}"
            ),
        )
        _ordered_ids_cache_invalidate(
            _ordered_ids_cache_key(
                self._config.persist_path,
                self._config.collection,
                reference,
            )
        )
        return rewritten

    def _rewrite_records(
        self,
        *,
        where: Mapping[str, object] | None,
        rebuild: Callable[[DocumentChunk], DocumentChunk],
        purpose: str,
    ) -> int:
        """Re-encode matching records' metadata, keeping IDs, text, and vectors."""
        kwargs: dict[str, object] = {
            "include": ["metadatas", "documents", "embeddings"]
        }
        if where is not None:
            kwargs["where"] = where
        try:
            result = self._collection.get(**kwargs)
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not read collection {self._collection.name!r} for "
                f"{purpose}: {exc}"
            ) from exc
        ids = result.get("ids") or []
        if not ids:
            return 0
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        embeddings = result.get("embeddings")
        if embeddings is None:
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: {purpose} requires stored "
                "embeddings, but none were returned"
            )
        if not (
            len(documents) == len(ids)
            and len(metadatas) == len(ids)
            and len(embeddings) == len(ids)
        ):
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: {purpose} get() returned "
                f"mismatched lengths ids={len(ids)} documents={len(documents)} "
                f"metadatas={len(metadatas)} embeddings={len(embeddings)}"
            )
        snapshot = _RecordSnapshot(
            ids=tuple(ids),
            embeddings=tuple(tuple(float(v) for v in row) for row in embeddings),
            documents=tuple(str(doc) for doc in documents),
            metadatas=tuple(dict(meta or {}) for meta in metadatas),
        )
        vectors: list[list[float]] = []
        texts: list[str] = []
        rewritten: list[dict[str, str | int]] = []
        for record_id, document, metadata, embedding in zip(
            ids, documents, metadatas, embeddings, strict=True
        ):
            raw_metadata = dict(metadata or {})
            chunk = rebuild(_decode_chunk(record_id, document, metadata))
            vectors.append(_validate_vector(list(embedding), f"record {record_id}"))
            texts.append(chunk.content)
            preserved_profile = raw_metadata.get(_KEY_EMBEDDING_PROFILE)
            preserved_hash = raw_metadata.get(_KEY_CHUNK_SHA256)
            rewritten.append(
                _encode_metadata(
                    chunk,
                    embedding_profile=(
                        preserved_profile
                        if isinstance(preserved_profile, str)
                        else None
                    ),
                    chunk_sha256=(
                        preserved_hash if isinstance(preserved_hash, str) else None
                    ),
                )
            )

        def write() -> None:
            self._collection.add(
                ids=list(ids),
                embeddings=vectors,
                documents=texts,
                metadatas=rewritten,
            )

        _delete_then_write(
            self._collection,
            ids=ids,
            snapshot=snapshot,
            write=write,
            failure_message=(
                f"could not rewrite {len(ids)} record(s) in collection "
                f"{self._collection.name!r} during {purpose}"
            ),
        )
        return len(ids)

    def count(self) -> int:
        """Return stored record count without loading documents or embeddings.

        Used by offline migrate verification and Compose oneshot so large
        corpora do not force a full collection hydrate into memory.
        """
        try:
            return int(self._collection.count())
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not count collection {self._collection.name!r}: {exc}"
            ) from exc

    def list_stored_identities(
        self,
    ) -> Sequence[tuple[str, str, str, int, str | None, str | None]]:
        """Return identity rows without loading embeddings (#574 merge inventory).

        Each row is ``(record_id, source_type, source_id, chunk_index,
        chunk_sha256, embedding_profile)``. Corrupt rows fail closed.
        """
        try:
            result = self._collection.get(include=["metadatas"])
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not read collection {self._collection.name!r} for "
                f"merge inventory: {exc}"
            ) from exc
        ids = result.get("ids") or []
        if not ids:
            return ()
        metadatas = result.get("metadatas") or []
        if len(metadatas) != len(ids):
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: merge inventory get() "
                f"returned mismatched lengths ids={len(ids)} "
                f"metadatas={len(metadatas)}"
            )
        rows: list[tuple[str, str, str, int, str | None, str | None]] = []
        for record_id, metadata in zip(ids, metadatas, strict=True):
            mapping = _require_mapping(metadata, record_id)
            profile = mapping.get(_KEY_EMBEDDING_PROFILE)
            sha = mapping.get(_KEY_CHUNK_SHA256)
            rows.append(
                (
                    str(record_id),
                    _require_str(mapping, _KEY_SOURCE_TYPE, record_id),
                    _require_str(mapping, _KEY_SOURCE_ID, record_id),
                    _chunk_index_value(mapping, record_id),
                    sha if isinstance(sha, str) else None,
                    profile if isinstance(profile, str) else None,
                )
            )
        return tuple(rows)

    def get_embedded_by_ids(
        self, record_ids: Sequence[str]
    ) -> Sequence[EmbeddedChunk]:
        """Load embedded chunks for the given record ids (merge copy path)."""
        ordered = [rid for rid in record_ids if rid]
        if not ordered:
            return ()
        try:
            result = self._collection.get(
                ids=list(ordered),
                include=["metadatas", "documents", "embeddings"],
            )
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not read collection {self._collection.name!r} by ids: "
                f"{exc}"
            ) from exc
        ids = result.get("ids") or []
        if not ids:
            return ()
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        embeddings = result.get("embeddings")
        if embeddings is None:
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: get_embedded_by_ids "
                "requires stored embeddings, but none were returned"
            )
        if not (
            len(documents) == len(ids)
            and len(metadatas) == len(ids)
            and len(embeddings) == len(ids)
        ):
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: get_embedded_by_ids "
                f"mismatched lengths ids={len(ids)} documents={len(documents)} "
                f"metadatas={len(metadatas)} embeddings={len(embeddings)}"
            )
        by_id: dict[str, EmbeddedChunk] = {}
        for record_id, document, metadata, embedding in zip(
            ids, documents, metadatas, embeddings, strict=True
        ):
            mapping = metadata if isinstance(metadata, dict) else {}
            profile = mapping.get(_KEY_EMBEDDING_PROFILE)
            by_id[str(record_id)] = EmbeddedChunk(
                chunk=_decode_chunk(record_id, document, metadata),
                vector=_validate_vector(list(embedding), f"record {record_id}"),
                embedding_profile=(
                    profile if isinstance(profile, str) and profile.strip() else None
                ),
            )
        missing = [rid for rid in ordered if rid not in by_id]
        if missing:
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: missing record id(s) "
                f"{missing!r}"
            )
        return tuple(by_id[rid] for rid in ordered)

    def list_embedded_chunks(self) -> Sequence[EmbeddedChunk]:
        """Return every stored chunk with its embedding for lexical hydrate.

        Empty collections yield an empty sequence. Composition rebuilds BM25
        from ``iter_lexical_chunk_pages`` instead, which omits embeddings.
        Record ids are snapshotted first, then embeddings are read in id
        batches so collections larger than SQLite's variable limit still
        return every live snapshot record. The returned sequence still holds
        every hydrated chunk in memory. Chunks added after the snapshot
        are omitted. Snapshot ids deleted before their batch read are omitted
        after a confirming ids-only read. A still-present id missing from its
        batch is retried, covering a delete-then-upsert replacement that
        landed in that window.

        Returns:
            Sequence[EmbeddedChunk]: Snapshot chunks that are still stored,
            each with its embedding, in snapshot order.

        Raises:
            ChromaStoreError: If the collection cannot be read, a hydrate
                page is incomplete, a record id is duplicated, a batch
                returns an unrequested id, or a snapshot id is still present
                after a bounded retry but was never returned.
        """
        return tuple(
            item
            for page in self._iter_hydrate_pages(include_embeddings=True)
            for item in page
        )

    def list_lexical_chunks(self) -> Sequence[EmbeddedChunk]:
        """Return every stored chunk for lexical indexing, without embeddings.

        Empty collections yield an empty sequence. Record ids are snapshotted
        first, then documents and metadata are read in id batches. Embeddings
        are omitted; each returned chunk carries a placeholder vector so
        ``EmbeddedChunk`` stays valid. The returned sequence still holds
        every hydrated chunk in memory. Prefer ``iter_lexical_chunk_pages``
        for BM25 cold-start hydrate.

        Returns:
            Sequence[EmbeddedChunk]: Snapshot chunks that are still stored,
            each with a placeholder vector, in snapshot order.

        Raises:
            ChromaStoreError: If the collection cannot be read, a hydrate
                page is incomplete, a record id is duplicated, a batch
                returns an unrequested id, or a snapshot id is still present
                after a bounded retry but was never returned.
        """
        return tuple(
            item
            for page in self.iter_lexical_chunk_pages()
            for item in page
        )

    def iter_lexical_chunk_pages(self) -> Iterator[tuple[EmbeddedChunk, ...]]:
        """Yield stored chunks for lexical indexing in bounded pages.

        Each page holds at most ``_LIST_EMBEDDED_PAGE_SIZE`` chunks. Pages
        contain documents and metadata only. Embeddings are not requested
        from Chroma, so hydrate peak memory stays proportional to one page
        plus the caller-retained corpus.

        Yields:
            tuple[EmbeddedChunk, ...]: One hydrate page in snapshot order.

        Raises:
            ChromaStoreError: If the collection cannot be read, a hydrate
                page is incomplete, a record id is duplicated, a batch
                returns an unrequested id, or a snapshot id is still present
                after a bounded retry but was never returned.
        """
        yield from self._iter_hydrate_pages(include_embeddings=False)

    def _snapshot_hydrate_ids(self) -> list[str]:
        """Return unique snapshot record ids for a lexical hydrate read."""
        try:
            snapshot = self._collection.get(include=[])
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not read collection {self._collection.name!r} for "
                f"lexical hydrate: {exc}"
            ) from exc
        raw_ids = snapshot.get("ids") or []
        snapshot_ids: list[str] = []
        seen_snapshot: set[str] = set()
        for record_id in raw_ids:
            record_key = str(record_id)
            if record_key in seen_snapshot:
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: lexical hydrate "
                    f"snapshot returned duplicate record id {record_key!r}"
                )
            seen_snapshot.add(record_key)
            snapshot_ids.append(record_key)
        return snapshot_ids

    def _iter_hydrate_pages(
        self, *, include_embeddings: bool
    ) -> Iterator[tuple[EmbeddedChunk, ...]]:
        """Yield hydrate pages, optionally including stored embeddings."""
        snapshot_ids = self._snapshot_hydrate_ids()
        if not snapshot_ids:
            return
        seen: set[str] = set()
        hydrate = (
            self._hydrate_embedded_records
            if include_embeddings
            else self._hydrate_lexical_records
        )
        for start in range(0, len(snapshot_ids), _LIST_EMBEDDED_PAGE_SIZE):
            batch = snapshot_ids[start : start + _LIST_EMBEDDED_PAGE_SIZE]
            by_id = hydrate(batch, seen=seen)
            missing = [record_id for record_id in batch if record_id not in by_id]
            retries = 0
            while missing:
                still_present = self._snapshot_ids_still_present(missing)
                if not still_present:
                    break
                if retries >= _LIST_EMBEDDED_MISSING_RETRY_ATTEMPTS:
                    raise ChromaStoreError(
                        f"collection {self._collection.name!r}: lexical hydrate "
                        f"omitted still-present record id(s) {still_present!r}"
                    )
                retries += 1
                by_id.update(hydrate(still_present, seen=seen))
                missing = [
                    record_id
                    for record_id in still_present
                    if record_id not in by_id
                ]
            page: list[EmbeddedChunk] = []
            for record_id in batch:
                item = by_id.get(record_id)
                if item is None:
                    continue
                seen.add(record_id)
                page.append(item)
            if page:
                yield tuple(page)

    def _hydrate_embedded_records(
        self,
        record_ids: Sequence[str],
        *,
        seen: set[str],
    ) -> dict[str, EmbeddedChunk]:
        """Read one hydrate batch of embeddings for the requested record ids.

        Args:
            record_ids (Sequence[str]): Snapshot ids requested in this read.
            seen (set[str]): Record ids already accepted from earlier batches.

        Returns:
            dict[str, EmbeddedChunk]: Hydrated chunks keyed by record id.
            Missing requested ids are omitted so the caller can retry or skip
            them.

        Raises:
            ChromaStoreError: If the collection cannot be read, embeddings are
                missing, lengths disagree, a record id is duplicated, or the
                read returns an unrequested id.
        """
        requested = set(record_ids)
        try:
            result = self._collection.get(
                ids=list(record_ids),
                include=["metadatas", "documents", "embeddings"],
            )
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not read collection {self._collection.name!r} for "
                f"lexical hydrate: {exc}"
            ) from exc
        ids = result.get("ids") or []
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        embeddings = result.get("embeddings")
        if ids and embeddings is None:
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: lexical hydrate "
                "requires stored embeddings, but none were returned"
            )
        if embeddings is None:
            embeddings = []
        if not (
            len(documents) == len(ids)
            and len(metadatas) == len(ids)
            and len(embeddings) == len(ids)
        ):
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: hydrate get() returned "
                f"mismatched lengths ids={len(ids)} documents={len(documents)} "
                f"metadatas={len(metadatas)} embeddings={len(embeddings)}"
            )
        by_id: dict[str, EmbeddedChunk] = {}
        for record_id, document, metadata, embedding in zip(
            ids, documents, metadatas, embeddings, strict=True
        ):
            record_key = str(record_id)
            if record_key in seen or record_key in by_id:
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: lexical hydrate "
                    f"returned duplicate record id {record_key!r}"
                )
            if record_key not in requested:
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: lexical hydrate "
                    f"returned unrequested record id {record_key!r}"
                )
            chunk = _decode_chunk(record_id, document, metadata)
            vector = _validate_vector(list(embedding), f"record {record_id}")
            by_id[record_key] = EmbeddedChunk(chunk=chunk, vector=vector)
        return by_id

    def _hydrate_lexical_records(
        self,
        record_ids: Sequence[str],
        *,
        seen: set[str],
    ) -> dict[str, EmbeddedChunk]:
        """Read one hydrate batch of documents and metadata without embeddings.

        Args:
            record_ids (Sequence[str]): Snapshot ids requested in this read.
            seen (set[str]): Record ids already accepted from earlier batches.

        Returns:
            dict[str, EmbeddedChunk]: Hydrated chunks keyed by record id.
            Missing requested ids are omitted so the caller can retry or skip
            them.

        Raises:
            ChromaStoreError: If the collection cannot be read, lengths
                disagree, a record id is duplicated, or the read returns an
                unrequested id.
        """
        requested = set(record_ids)
        try:
            result = self._collection.get(
                ids=list(record_ids),
                include=["metadatas", "documents"],
            )
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not read collection {self._collection.name!r} for "
                f"lexical hydrate: {exc}"
            ) from exc
        ids = result.get("ids") or []
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        if not (len(documents) == len(ids) and len(metadatas) == len(ids)):
            raise ChromaStoreError(
                f"collection {self._collection.name!r}: hydrate get() returned "
                f"mismatched lengths ids={len(ids)} documents={len(documents)} "
                f"metadatas={len(metadatas)}"
            )
        by_id: dict[str, EmbeddedChunk] = {}
        for record_id, document, metadata in zip(
            ids, documents, metadatas, strict=True
        ):
            record_key = str(record_id)
            if record_key in seen or record_key in by_id:
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: lexical hydrate "
                    f"returned duplicate record id {record_key!r}"
                )
            if record_key not in requested:
                raise ChromaStoreError(
                    f"collection {self._collection.name!r}: lexical hydrate "
                    f"returned unrequested record id {record_key!r}"
                )
            chunk = _decode_chunk(record_id, document, metadata)
            by_id[record_key] = EmbeddedChunk(
                chunk=chunk, vector=_LEXICAL_PLACEHOLDER_VECTOR
            )
        return by_id

    def _snapshot_ids_still_present(self, record_ids: Sequence[str]) -> list[str]:
        """Return snapshot ids that a later ids-only read still finds."""
        present: list[str] = []
        seen: set[str] = set()
        for start in range(0, len(record_ids), _LIST_EMBEDDED_PAGE_SIZE):
            batch = list(record_ids[start : start + _LIST_EMBEDDED_PAGE_SIZE])
            try:
                result = self._collection.get(ids=batch, include=[])
            except (ChromaError, ValueError) as exc:
                raise ChromaStoreError(
                    f"could not read collection {self._collection.name!r} for "
                    f"lexical hydrate: {exc}"
                ) from exc
            requested = set(batch)
            for record_id in result.get("ids") or []:
                record_key = str(record_id)
                if record_key in requested and record_key not in seen:
                    seen.add(record_key)
                    present.append(record_key)
        return present

    def search(
        self,
        vector: Vector,
        limit: int,
        *,
        metadata_filters: Mapping[str, str] | None = None,
    ) -> Sequence[ScoredChunk]:
        """Return the nearest chunks to `vector`. See `domain.ports.VectorStore`.

        Scores are cosine similarity in [-1.0, 1.0], nearest first, never
        clamped. Filters (when present) are applied before `limit`. chromadb
        1.5.9 returns fewer results than requested without error or warning, so
        an over-large `limit` simply returns everything.
        """
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ChromaStoreError(f"limit must be an int, got {limit!r}")
        if limit <= 0:
            return ()
        query = _validate_vector(vector, "query")
        where = _where_from_metadata_filters(metadata_filters)
        query_kwargs: dict[str, object] = {
            "query_embeddings": [query],
            "n_results": limit,
            "include": ["documents", "metadatas", "distances"],
        }
        if where is not None:
            query_kwargs["where"] = where
        try:
            result = self._collection.query(**query_kwargs)
        except (ChromaError, ValueError) as exc:
            raise ChromaStoreError(
                f"could not query collection {self._collection.name!r}: {exc}"
            ) from exc
        return _decode_results(result)
