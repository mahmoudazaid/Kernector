"""Lexical hydrate reads every stored chunk, including large collections."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.config import ChromaSettings
from infrastructure.lexical.bm25 import Bm25LexicalIndex
from infrastructure.vectorstore.chroma import (
    ChromaStoreError,
    ChromaVectorStore,
    _LIST_EMBEDDED_PAGE_SIZE,
)
from infrastructure.vectorstore.workspace_path import workspace_chroma_persist_path

COLLECTION = "kernector_knowledge"
ALIGNED = (1.0, 0.0, 0.0)
EMBEDDED_HYDRATE_INCLUDE = ["metadatas", "documents", "embeddings"]
LEXICAL_HYDRATE_INCLUDE = ["metadatas", "documents"]
HydrateLister = Callable[[ChromaVectorStore], Sequence[EmbeddedChunk]]


def _store(path: Path, collection: str = COLLECTION) -> ChromaVectorStore:
    return ChromaVectorStore(
        ChromaSettings(persist_path=path, collection=collection)
    )


def _embedded(
    source_id: str,
    content: str,
    *,
    index: int = 0,
    title: str | None = None,
) -> EmbeddedChunk:
    metadata = SourceMetadata(
        SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
        title=title or source_id,
    )
    return EmbeddedChunk(
        chunk=DocumentChunk(metadata=metadata, index=index, content=content),
        vector=list(ALIGNED),
    )


def _sqlite_variable_limit() -> int:
    connection = sqlite3.connect(":memory:")
    try:
        return int(connection.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
    finally:
        connection.close()


def _is_hydrate_read(kwargs: dict[str, object], hydrate_include: list[str]) -> bool:
    return kwargs.get("include") == hydrate_include and kwargs.get("ids") is not None


def _copy_hydrate_fields(
    result: dict[str, object],
    hydrate_include: list[str],
) -> dict[str, list[object]] | None:
    ids = list(result.get("ids") or [])
    documents = list(result.get("documents") or [])
    metadatas = list(result.get("metadatas") or [])
    copied: dict[str, list[object]] = {
        "ids": ids,
        "documents": documents,
        "metadatas": metadatas,
    }
    if "embeddings" in hydrate_include:
        embeddings = result.get("embeddings")
        if embeddings is None:
            return None
        copied["embeddings"] = list(embeddings)
    return copied


def _append_duplicate_record(
    copied: dict[str, list[object]],
) -> dict[str, list[object]]:
    duplicated = {key: values + [values[0]] for key, values in copied.items()}
    return duplicated


def _drop_record_at(
    copied: dict[str, list[object]],
    drop_at: int,
) -> dict[str, list[object]]:
    shortened = {
        key: values[:drop_at] + values[drop_at + 1 :] for key, values in copied.items()
    }
    return shortened


def _append_unrequested_record(
    copied: dict[str, list[object]],
) -> dict[str, list[object]]:
    extra = {key: list(values) for key, values in copied.items()}
    extra["ids"] = extra["ids"] + ["unrequested-id"]
    extra["documents"] = extra["documents"] + [extra["documents"][0]]
    extra["metadatas"] = extra["metadatas"] + [extra["metadatas"][0]]
    if "embeddings" in extra:
        extra["embeddings"] = extra["embeddings"] + [extra["embeddings"][0]]
    return extra


HYDRATE_PATHS = pytest.mark.parametrize(
    ("list_chunks", "hydrate_include"),
    [
        pytest.param(
            ChromaVectorStore.list_embedded_chunks,
            EMBEDDED_HYDRATE_INCLUDE,
            id="embedded",
        ),
        pytest.param(
            ChromaVectorStore.list_lexical_chunks,
            LEXICAL_HYDRATE_INCLUDE,
            id="lexical",
        ),
    ],
)


def test_list_embedded_chunks_returns_every_record_above_sqlite_variable_limit(
    tmp_path: Path,
) -> None:
    """A collection larger than SQLite's parameter limit must hydrate fully."""
    store = _store(tmp_path / "chroma")
    expected = _sqlite_variable_limit() + 1
    batch_size = 500
    for start in range(0, expected, batch_size):
        store.upsert(
            [
                _embedded(f"doc-{index}", f"body {index} token-{index}")
                for index in range(start, min(start + batch_size, expected))
            ]
        )

    listed = store.list_embedded_chunks()
    source_ids = [item.chunk.source_id for item in listed]

    assert store.count() == expected
    assert len(listed) == expected
    assert len(set(source_ids)) == expected
    assert set(source_ids) == {f"doc-{index}" for index in range(expected)}
    first = next(item for item in listed if item.chunk.source_id == "doc-0")
    assert tuple(first.vector) == ALIGNED
    assert first.chunk.content == "body 0 token-0"
    assert first.chunk.metadata.title == "doc-0"


def test_list_embedded_chunks_returns_empty_sequence_for_empty_collection(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    assert store.count() == 0
    assert store.list_embedded_chunks() == ()


def test_list_embedded_chunks_returns_small_collection_records(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert(
        [
            _embedded("alpha", "alpha body", title="Alpha"),
            _embedded("beta", "beta body", title="Beta"),
        ]
    )

    listed = store.list_embedded_chunks()
    by_id = {item.chunk.source_id: item for item in listed}

    assert len(listed) == 2
    assert set(by_id) == {"alpha", "beta"}
    assert by_id["alpha"].chunk.content == "alpha body"
    assert by_id["alpha"].chunk.metadata.title == "Alpha"
    assert tuple(by_id["beta"].vector) == ALIGNED


def test_list_embedded_chunks_returns_every_record_across_multiple_pages(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    expected = 501
    store.upsert(
        [_embedded(f"page-{index}", f"page body {index}") for index in range(expected)]
    )

    listed = store.list_embedded_chunks()
    source_ids = [item.chunk.source_id for item in listed]

    assert store.count() == expected
    assert len(listed) == expected
    assert len(set(source_ids)) == expected
    assert set(source_ids) == {f"page-{index}" for index in range(expected)}


def test_list_embedded_chunks_preserves_workspace_isolation(tmp_path: Path) -> None:
    root = tmp_path / "chroma"
    alpha = _store(workspace_chroma_persist_path(root, "alpha-ws"))
    beta = _store(workspace_chroma_persist_path(root, "beta-ws"))
    alpha.upsert(
        [_embedded(f"alpha-{index}", f"alpha body {index}") for index in range(501)]
    )
    beta.upsert(
        [_embedded(f"beta-{index}", f"beta body {index}") for index in range(3)]
    )

    alpha_ids = {item.chunk.source_id for item in alpha.list_embedded_chunks()}
    beta_ids = {item.chunk.source_id for item in beta.list_embedded_chunks()}

    assert alpha.count() == 501
    assert beta.count() == 3
    assert alpha_ids == {f"alpha-{index}" for index in range(501)}
    assert beta_ids == {f"beta-{index}" for index in range(3)}
    assert alpha_ids.isdisjoint(beta_ids)


def test_hybrid_lexical_hydration_indexes_paged_embedded_chunks(
    tmp_path: Path,
) -> None:
    persist = tmp_path / "chroma"
    writer = _store(persist)
    writer.upsert(
        [
            _embedded(f"doc-{index}", f"document {index} filler")
            for index in range(500)
        ]
        + [_embedded("needle", "unique ERR-4021 lexical token")]
    )

    reader = _store(persist)
    lexical = Bm25LexicalIndex()
    for page in reader.iter_lexical_chunk_pages():
        lexical.ingest(page)
    lexical.rebuild()
    hits = lexical.search("ERR-4021", 5)

    assert reader.count() == 501
    assert len(hits) >= 1
    assert hits[0].chunk.source_id == "needle"


def test_iter_lexical_chunk_pages_omits_embeddings_and_bounds_page_size(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _store(tmp_path / "chroma")
    expected = 501
    store.upsert(
        [_embedded(f"page-{index}", f"page body {index}") for index in range(expected)]
    )
    includes: list[object] = []
    real_get = store._collection.get

    def tracking_get(**kwargs: object) -> object:
        includes.append(kwargs.get("include"))
        return real_get(**kwargs)

    monkeypatch.setattr(store._collection, "get", tracking_get)

    pages = list(store.iter_lexical_chunk_pages())
    listed = [item for page in pages for item in page]

    assert len(listed) == expected
    assert all(len(page) <= _LIST_EMBEDDED_PAGE_SIZE for page in pages)
    assert all(tuple(item.vector) == (0.0,) for item in listed)
    assert all(item.chunk.content.startswith("page body ") for item in listed)
    hydrate_includes = [item for item in includes if item not in ([], None)]
    assert hydrate_includes
    assert all("embeddings" not in (include or []) for include in hydrate_includes)


def test_list_lexical_chunks_returns_every_record_above_sqlite_variable_limit(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path / "chroma")
    expected = _sqlite_variable_limit() + 1
    batch_size = 500
    for start in range(0, expected, batch_size):
        store.upsert(
            [
                _embedded(f"lex-{index}", f"lex body {index}")
                for index in range(start, min(start + batch_size, expected))
            ]
        )

    listed = store.list_lexical_chunks()
    source_ids = [item.chunk.source_id for item in listed]

    assert store.count() == expected
    assert len(listed) == expected
    assert set(source_ids) == {f"lex-{index}" for index in range(expected)}
    assert all(tuple(item.vector) == (0.0,) for item in listed)


@HYDRATE_PATHS
def test_hydrate_keeps_live_chunks_when_write_lands_between_batches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    """A delete+add during hydrate must not drop another source's live chunk."""
    store = _store(tmp_path / "chroma")
    expected = _LIST_EMBEDDED_PAGE_SIZE + 1
    store.upsert(
        [_embedded(f"d{index}", f"body {index}") for index in range(expected)]
    )
    real_get = store._collection.get
    injected = {"done": False}

    def spy_get(**kwargs: object) -> object:
        result = real_get(**kwargs)
        if not injected["done"] and _is_hydrate_read(kwargs, hydrate_include):
            injected["done"] = True
            store.delete_source(SourceReference("d0", SourceType.KNOWLEDGE_DOCUMENT))
            store.upsert([_embedded("new-after-first-batch", "new body")])
        return result

    monkeypatch.setattr(store._collection, "get", spy_get)

    listed = list_chunks(store)
    source_ids = {item.chunk.source_id for item in listed}

    assert injected["done"] is True
    assert f"d{expected - 1}" in source_ids
    assert {f"d{index}" for index in range(1, expected)} <= source_ids


@HYDRATE_PATHS
def test_hydrate_returns_replaced_chunk_after_delete_read_upsert(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    """A delete-then-upsert during hydrate must return the live replacement."""
    store = _store(tmp_path / "chroma")
    store.upsert(
        [
            _embedded("keep", "keep body"),
            _embedded("gone", "gone body"),
        ]
    )
    real_get = store._collection.get
    injected = {"done": False}

    def spy_get(**kwargs: object) -> object:
        if not injected["done"] and _is_hydrate_read(kwargs, hydrate_include):
            injected["done"] = True
            store.delete_source(SourceReference("gone", SourceType.KNOWLEDGE_DOCUMENT))
            result = real_get(**kwargs)
            store.upsert([_embedded("gone", "replaced body")])
            return result
        return real_get(**kwargs)

    monkeypatch.setattr(store._collection, "get", spy_get)

    listed = list_chunks(store)
    by_source = {item.chunk.source_id: item for item in listed}

    assert injected["done"] is True
    assert set(by_source) == {"keep", "gone"}
    assert by_source["gone"].chunk.content == "replaced body"
    assert by_source["keep"].chunk.content == "keep body"


@HYDRATE_PATHS
def test_hydrate_omits_snapshot_ids_deleted_before_batch_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    """A snapshot id deleted before its batch is omitted after confirming it is gone."""
    store = _store(tmp_path / "chroma")
    store.upsert(
        [
            _embedded("keep", "keep body"),
            _embedded("gone", "gone body"),
        ]
    )
    real_get = store._collection.get
    deleted = {"done": False}

    def spy_get(**kwargs: object) -> object:
        if not deleted["done"] and _is_hydrate_read(kwargs, hydrate_include):
            deleted["done"] = True
            store.delete_source(SourceReference("gone", SourceType.KNOWLEDGE_DOCUMENT))
        return real_get(**kwargs)

    monkeypatch.setattr(store._collection, "get", spy_get)

    listed = list_chunks(store)
    source_ids = {item.chunk.source_id for item in listed}

    assert deleted["done"] is True
    assert source_ids == {"keep"}


@HYDRATE_PATHS
def test_hydrate_raises_on_duplicate_record_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert(
        [
            _embedded("alpha", "alpha body"),
            _embedded("beta", "beta body"),
        ]
    )
    real_get = store._collection.get

    def duplicate_get(**kwargs: object) -> object:
        result = real_get(**kwargs)
        if not _is_hydrate_read(kwargs, hydrate_include):
            return result
        copied = _copy_hydrate_fields(dict(result), hydrate_include)
        if not copied or not copied["ids"]:
            return result
        duplicated = dict(result)
        duplicated.update(_append_duplicate_record(copied))
        return duplicated

    monkeypatch.setattr(store._collection, "get", duplicate_get)

    with pytest.raises(ChromaStoreError, match="duplicate record id"):
        list_chunks(store)


@HYDRATE_PATHS
def test_hydrate_raises_when_omitting_still_present_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert(
        [
            _embedded("alpha", "alpha body"),
            _embedded("beta", "beta body"),
        ]
    )
    real_get = store._collection.get
    omitted_id: str | None = None

    def short_get(**kwargs: object) -> object:
        nonlocal omitted_id
        result = real_get(**kwargs)
        if not _is_hydrate_read(kwargs, hydrate_include):
            return result
        copied = _copy_hydrate_fields(dict(result), hydrate_include)
        if copied is None:
            return result
        ids = [str(record_id) for record_id in copied["ids"]]
        if omitted_id is None and len(ids) >= 2:
            omitted_id = ids[-1]
        if omitted_id is None or omitted_id not in ids:
            return result
        shortened = dict(result)
        shortened.update(_drop_record_at(copied, ids.index(omitted_id)))
        return shortened

    monkeypatch.setattr(store._collection, "get", short_get)

    with pytest.raises(ChromaStoreError, match="omitted still-present"):
        list_chunks(store)


@HYDRATE_PATHS
def test_hydrate_raises_on_mismatched_hydrate_lengths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert([_embedded("alpha", "alpha body")])
    real_get = store._collection.get

    def mismatched_get(**kwargs: object) -> object:
        result = real_get(**kwargs)
        if not _is_hydrate_read(kwargs, hydrate_include):
            return result
        mismatched = dict(result)
        documents = list(result.get("documents") or [])
        mismatched["documents"] = documents + ["extra"]
        return mismatched

    monkeypatch.setattr(store._collection, "get", mismatched_get)

    with pytest.raises(ChromaStoreError, match="mismatched lengths"):
        list_chunks(store)


def test_list_embedded_chunks_raises_when_embeddings_are_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert([_embedded("alpha", "alpha body")])
    real_get = store._collection.get

    def missing_embeddings_get(**kwargs: object) -> object:
        result = real_get(**kwargs)
        if kwargs.get("include") != EMBEDDED_HYDRATE_INCLUDE:
            return result
        missing = dict(result)
        missing["embeddings"] = None
        return missing

    monkeypatch.setattr(store._collection, "get", missing_embeddings_get)

    with pytest.raises(ChromaStoreError, match="requires stored embeddings"):
        store.list_embedded_chunks()


@HYDRATE_PATHS
def test_hydrate_raises_on_unrequested_record_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert([_embedded("alpha", "alpha body")])
    real_get = store._collection.get

    def extra_id_get(**kwargs: object) -> object:
        result = real_get(**kwargs)
        if not _is_hydrate_read(kwargs, hydrate_include):
            return result
        copied = _copy_hydrate_fields(dict(result), hydrate_include)
        if not copied or not copied["ids"]:
            return result
        extra = dict(result)
        extra.update(_append_unrequested_record(copied))
        return extra

    monkeypatch.setattr(store._collection, "get", extra_id_get)

    with pytest.raises(ChromaStoreError, match="unrequested record id"):
        list_chunks(store)


@HYDRATE_PATHS
def test_hydrate_raises_on_duplicate_snapshot_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_chunks: HydrateLister,
    hydrate_include: list[str],
) -> None:
    store = _store(tmp_path / "chroma")
    store.upsert([_embedded("alpha", "alpha body")])
    real_get = store._collection.get

    def duplicate_snapshot_get(**kwargs: object) -> object:
        result = real_get(**kwargs)
        if kwargs.get("include") != [] or kwargs.get("ids") is not None:
            return result
        ids = list(result.get("ids") or [])
        duplicated = dict(result)
        duplicated["ids"] = ids + ids
        return duplicated

    monkeypatch.setattr(store._collection, "get", duplicate_snapshot_get)

    with pytest.raises(ChromaStoreError, match="snapshot returned duplicate"):
        list_chunks(store)
