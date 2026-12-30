"""Workspace-scoped contract revision store (#737)."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

from domain.contract_change.models import (
    ContractDocumentProvenance,
    NormalizationFidelity,
)
from domain.contract_change.revisions import ContractRevisionDraft
from domain.knowledge import SourceReference
from infrastructure.contract_change.errors import ContractChangeStoreError
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore

WS_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
WS_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def _draft(raw: bytes, *, project_id: str = "proj", contract_id: str = "api") -> ContractRevisionDraft:
    return ContractRevisionDraft(
        project_id=project_id,
        contract_id=contract_id,
        original_bytes=raw,
        provenance=ContractDocumentProvenance(source_kind="upload", locator="spec.json"),
    )


def test_ingest_is_idempotent_and_keeps_distinct_history(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    first = store.ingest(_draft(b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'))
    again = store.ingest(_draft(b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'))
    other = store.ingest(_draft(b'{"openapi":"3.0.3","info":{"title":"t","version":"2"},"paths":{}}'))
    assert again.revision_id == first.revision_id
    assert other.revision_id != first.revision_id
    history = store.list_history(project_id="proj", contract_id="api")
    assert [item.revision_id for item in history] == [first.revision_id, other.revision_id]


def test_pair_selection_roundtrip(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    baseline = store.ingest(_draft(b"one"))
    candidate = store.ingest(_draft(b"two"))
    selection = store.select_pair(
        project_id="proj",
        contract_id="api",
        baseline_revision_id=baseline.revision_id,
        candidate_revision_id=candidate.revision_id,
    )
    loaded = store.get_selection(project_id="proj", contract_id="api")
    assert loaded == selection
    assert loaded is not None
    assert loaded.baseline_revision_id == baseline.revision_id


def test_cross_workspace_revision_is_invisible(tmp_path: Path) -> None:
    path = tmp_path / "cc.sqlite"
    left = SqlContractRevisionStore(path, WS_A)
    right = SqlContractRevisionStore(path, WS_B)
    stored = left.ingest(_draft(b"secret-bytes"))
    assert right.get(stored.revision_id) is None
    assert right.list_history(project_id="proj", contract_id="api") == ()


def test_cross_contract_pair_is_rejected(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    baseline = store.ingest(_draft(b"one", contract_id="api"))
    other = store.ingest(_draft(b"two", contract_id="other"))
    with pytest.raises(ContractChangeStoreError, match="outside"):
        store.select_pair(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=baseline.revision_id,
            candidate_revision_id=other.revision_id,
        )


@pytest.mark.parametrize("workspace_key", ["ws-a", "local"])
def test_legacy_workspace_slug_is_rejected(
    tmp_path: Path, workspace_key: str
) -> None:
    with pytest.raises(ContractChangeStoreError, match="workspace_uuid"):
        SqlContractRevisionStore(tmp_path / "cc.sqlite", workspace_key)


def test_blank_workspace_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ContractChangeStoreError, match="workspace"):
        SqlContractRevisionStore(tmp_path / "cc.sqlite", "  ")


def test_persist_original_and_normalized_success_metadata(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    raw = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
    stored = store.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw,
            provenance=ContractDocumentProvenance(
                source_kind="upload",
                locator="spec.json",
                source_reference=SourceReference(
                    source_id="spec.json", source_type="upload"
                ),
            ),
            normalized_bytes=raw + b"\n",
            normalized_fingerprint="fp-norm",
            normalizer_version="normalizer.v1",
            media_hint="json",
            declared_format="openapi_3_0",
            normalized_format="openapi_3_0",
            openapi_version="3.0.3",
            fidelity=NormalizationFidelity.EXACT,
            warnings=(),
        )
    )
    loaded = store.get(stored.revision_id)
    assert loaded is not None
    assert loaded.original_bytes == raw
    assert loaded.normalized_bytes == raw + b"\n"
    assert loaded.normalized_format == "openapi_3_0"
    assert loaded.openapi_version == "3.0.3"
    assert loaded.fidelity is NormalizationFidelity.EXACT
    assert loaded.warnings == ()
    assert loaded.normalizer_version == "normalizer.v1"
    assert loaded.media_hint == "json"
    assert loaded.declared_format == "openapi_3_0"


def test_idempotent_ingest_keeps_first_provenance(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    raw = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
    first = store.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw,
            provenance=ContractDocumentProvenance(
                source_kind="upload",
                locator="first.json",
                source_reference=SourceReference(
                    source_id="first.json", source_type="upload"
                ),
            ),
        )
    )
    again = store.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw,
            provenance=ContractDocumentProvenance(
                source_kind="upload",
                locator="second.json",
                source_reference=SourceReference(
                    source_id="second.json", source_type="upload"
                ),
            ),
        )
    )
    assert again.revision_id == first.revision_id
    assert again.provenance.locator == "first.json"
    assert again.provenance.source_reference is not None
    assert again.provenance.source_reference.source_id == "first.json"


def test_unset_selection_is_none(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    assert store.get_selection(project_id="proj", contract_id="api") is None


def test_identical_revision_ids_are_rejected(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    stored = store.ingest(_draft(b"one"))
    with pytest.raises(ContractChangeStoreError, match="differ"):
        store.select_pair(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=stored.revision_id,
            candidate_revision_id=stored.revision_id,
        )


def test_attach_normalized_is_write_once(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    stored = store.ingest(_draft(b'{"openapi":"3.0.3"}'))
    first = store.attach_normalized(
        stored.revision_id,
        normalized_bytes=b'{"openapi":"3.0.3","normalized":1}',
        normalized_fingerprint="fp-1",
    )
    again = store.attach_normalized(
        stored.revision_id,
        normalized_bytes=b'{"openapi":"3.0.3","normalized":1}',
        normalized_fingerprint="fp-1",
    )
    assert first is not None
    assert again is not None
    assert again.normalized_bytes == first.normalized_bytes
    with pytest.raises(ContractChangeStoreError, match="already attached"):
        store.attach_normalized(
            stored.revision_id,
            normalized_bytes=b'{"openapi":"3.0.3","normalized":2}',
            normalized_fingerprint="fp-2",
        )
    loaded = store.get(stored.revision_id)
    assert loaded is not None
    assert loaded.normalized_bytes == first.normalized_bytes


def test_attach_normalized_keeps_a_later_normalizer_version(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    stored = store.ingest(_draft(b'{"openapi":"3.0.3"}'))
    first = store.attach_normalized(
        stored.revision_id,
        normalized_bytes=b'{"openapi":"3.0.3"}',
        normalized_fingerprint="fp-v1",
        normalizer_version="normalizer.v1",
    )
    second = store.attach_normalized(
        stored.revision_id,
        normalized_bytes=b'{"openapi":"3.0.3"}\n',
        normalized_fingerprint="fp-v2",
        normalizer_version="normalizer.v2",
    )
    assert first is not None
    assert second is not None
    assert second.normalized_bytes == first.normalized_bytes
    again = store.attach_normalized(
        stored.revision_id,
        normalized_bytes=b'{"openapi":"3.0.3"}\n',
        normalized_fingerprint="fp-v2",
        normalizer_version="normalizer.v2",
    )
    assert again is not None
    with pytest.raises(ContractChangeStoreError, match="already attached"):
        store.attach_normalized(
            stored.revision_id,
            normalized_bytes=b'{"openapi":"3.0.3","other":true}',
            normalized_fingerprint="fp-v2-diff",
            normalizer_version="normalizer.v2",
        )


def test_reingest_keeps_a_later_normalizer_version(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    raw = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
    provenance = ContractDocumentProvenance(source_kind="upload", locator="spec.json")
    first = store.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw,
            provenance=provenance,
            normalized_bytes=raw,
            normalized_fingerprint="fp-v1",
        )
    )
    again = store.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw,
            provenance=provenance,
            normalized_bytes=raw + b"\n",
            normalized_fingerprint="fp-v2",
            normalizer_version="normalizer.v2",
        )
    )
    assert again.revision_id == first.revision_id
    assert store._normalized_for(first.revision_id, "normalizer.v1") == (raw, "fp-v1")
    assert store._normalized_for(first.revision_id, "normalizer.v2") == (
        raw + b"\n",
        "fp-v2",
    )
    with pytest.raises(ContractChangeStoreError, match="already attached"):
        store.ingest(
            ContractRevisionDraft(
                project_id="proj",
                contract_id="api",
                original_bytes=raw,
                provenance=provenance,
                normalized_bytes=raw + b"\n\n",
                normalized_fingerprint="fp-v2-diff",
                normalizer_version="normalizer.v2",
            )
        )


def test_new_ingest_stores_normalized_bytes_under_the_draft_version(
    tmp_path: Path,
) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    raw = b'{"openapi":"3.0.3","info":{"title":"t","version":"2"},"paths":{}}'
    stored = store.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw,
            provenance=ContractDocumentProvenance(
                source_kind="upload", locator="spec.json"
            ),
            normalized_bytes=raw + b"\n",
            normalized_fingerprint="fp-new-v2",
            normalizer_version="normalizer.v2",
        )
    )
    assert stored.normalized_bytes is None
    assert store._normalized_for(stored.revision_id, "normalizer.v1") is None
    assert store._normalized_for(stored.revision_id, "normalizer.v2") == (
        raw + b"\n",
        "fp-new-v2",
    )


def test_revision_reads_wrap_sqlite_errors(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    stored = store.ingest(_draft(b"one"))

    @contextmanager
    def boom():
        raise sqlite3.OperationalError("disk I/O error")
        yield  # pragma: no cover

    store._connect = boom  # type: ignore[method-assign]
    with pytest.raises(ContractChangeStoreError, match="could not read"):
        store.get(stored.revision_id)
    with pytest.raises(ContractChangeStoreError, match="could not read"):
        store.list_history(project_id="proj", contract_id="api")
    with pytest.raises(ContractChangeStoreError, match="could not read"):
        store.list_history_metadata(project_id="proj", contract_id="api")
    with pytest.raises(ContractChangeStoreError, match="could not read"):
        store.get_selection(project_id="proj", contract_id="api")


def test_ingest_reporting_created_flag_is_transactional(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    raw = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
    first, created = store.ingest_reporting(_draft(raw))
    again, created_again = store.ingest_reporting(_draft(raw))
    assert created is True
    assert created_again is False
    assert again.revision_id == first.revision_id


def test_concurrent_identical_ingest_reports_one_create(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    raw = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
    barrier = threading.Barrier(2)
    created_flags: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        _stored, created = store.ingest_reporting(_draft(raw))
        with lock:
            created_flags.append(created)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert created_flags.count(True) == 1
    assert created_flags.count(False) == 1
    history = store.list_history(project_id="proj", contract_id="api")
    assert len(history) == 1


def test_list_history_metadata_omits_payload_bytes(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_A)
    stored = store.ingest(_draft(b'{"openapi":"3.0.3"}'))
    listed = store.list_history_metadata(project_id="proj", contract_id="api")
    assert [item.revision_id for item in listed] == [stored.revision_id]
    assert listed[0].content_fingerprint == stored.content_fingerprint
    assert not hasattr(listed[0], "original_bytes")

