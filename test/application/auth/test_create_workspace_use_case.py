"""#583 Seam 6: CreateWorkspace use case — auth before validation."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.auth.create_workspace import (
    CreateWorkspace,
    WorkspaceCreateDeniedError,
)
from domain.auth.models import WorkspaceRecord
from domain.auth.workspace_lifecycle_audit import WorkspaceLifecycleAuditEvent
from domain.auth.workspace_validation import (
    DuplicateWorkspaceError,
    WorkspaceValidationError,
)


@dataclass
class _FakeStore:
    created: list[tuple[str, str, str]] = field(default_factory=list)
    audits: list[WorkspaceLifecycleAuditEvent] = field(default_factory=list)
    raise_duplicate: bool = False
    fail_append: bool = False

    def create_workspace(
        self,
        workspace_id: str,
        name: str,
        *,
        created_by_user_id: str,
    ) -> WorkspaceRecord:
        if self.raise_duplicate:
            raise DuplicateWorkspaceError(f"workspace {workspace_id!r} exists")
        self.created.append((workspace_id, name, created_by_user_id))
        self.audits.append(
            WorkspaceLifecycleAuditEvent(
                event_id="evt_success",
                occurred_at="2026-01-01T00:00:00+00:00",
                actor_user_id=created_by_user_id,
                action="workspace.create",
                workspace_id=workspace_id,
                outcome="succeeded",
                detail_code=None,
            )
        )
        return WorkspaceRecord(
            workspace_id=workspace_id,
            name=name,
            lifecycle="active",
            created_by_user_id=created_by_user_id,
        )

    def append_workspace_lifecycle_audit(
        self, event: WorkspaceLifecycleAuditEvent
    ) -> None:
        if self.fail_append:
            raise RuntimeError("audit sink down")
        self.audits.append(event)


def test_unauthorized_malformed_request_audits_denied_without_workspace_id() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: False,
    )
    with pytest.raises(WorkspaceCreateDeniedError):
        use_case.execute(
            actor_user_id="u_deny",
            payload={"workspace_id": "!!!bad!!!", "name": ""},
        )
    assert store.created == []
    assert len(store.audits) == 1
    assert store.audits[0].outcome == "denied"
    assert store.audits[0].detail_code == "forbidden"
    assert store.audits[0].workspace_id is None


def test_unauthorized_structurally_invalid_body_audits_denied() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: False,
    )
    with pytest.raises(WorkspaceCreateDeniedError):
        use_case.execute(
            actor_user_id="u_deny",
            payload={"name": 1},
        )
    assert store.created == []
    assert store.audits[0].outcome == "denied"
    assert store.audits[0].detail_code == "forbidden"
    assert store.audits[0].workspace_id is None


def test_invalid_id_audits_without_raw_workspace_id() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: True,
    )
    with pytest.raises(WorkspaceValidationError):
        use_case.execute(
            actor_user_id="u1",
            payload={"workspace_id": "bad id", "name": "Ok Name"},
        )
    assert store.created == []
    assert store.audits[0].outcome == "invalid"
    assert store.audits[0].detail_code == "invalid_workspace_id"
    assert store.audits[0].workspace_id is None


def test_invalid_name_audits_validated_workspace_id_only() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: True,
    )
    with pytest.raises(WorkspaceValidationError):
        use_case.execute(
            actor_user_id="u1",
            payload={"workspace_id": "ws_ok", "name": ""},
        )
    assert store.audits[0].outcome == "invalid"
    assert store.audits[0].detail_code == "invalid_name"
    assert store.audits[0].workspace_id == "ws_ok"


def test_shape_error_audits_invalid_body() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: True,
    )
    with pytest.raises(WorkspaceValidationError, match="only contain"):
        use_case.execute(
            actor_user_id="u1",
            payload={"workspace_id": "ws_x", "name": "x", "extra": 1},
        )
    assert store.created == []
    assert store.audits[0].outcome == "invalid"
    assert store.audits[0].detail_code == "invalid_body"
    assert store.audits[0].workspace_id == "ws_x"


def test_null_payload_audits_invalid_body() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: True,
    )
    with pytest.raises(WorkspaceValidationError):
        use_case.execute(actor_user_id="u1", payload=None)
    assert store.audits[0].outcome == "invalid"
    assert store.audits[0].detail_code == "invalid_body"
    assert store.audits[0].workspace_id is None


def test_success_creates_and_does_not_double_append() -> None:
    store = _FakeStore()
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: True,
    )
    record = use_case.execute(
        actor_user_id="u1",
        payload={"workspace_id": "ws_ok", "name": "  Hello  "},
    )
    assert record.workspace_id == "ws_ok"
    assert record.name == "Hello"
    assert store.created == [("ws_ok", "Hello", "u1")]
    assert [a.outcome for a in store.audits] == ["succeeded"]


def test_duplicate_audits_invalid_with_validated_id() -> None:
    store = _FakeStore(raise_duplicate=True)
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: True,
    )
    with pytest.raises(DuplicateWorkspaceError):
        use_case.execute(
            actor_user_id="u1",
            payload={"workspace_id": "ws_taken", "name": "Name"},
        )
    assert store.audits[0].outcome == "invalid"
    assert store.audits[0].detail_code == "workspace_id_taken"
    assert store.audits[0].workspace_id == "ws_taken"


def test_failed_audit_append_does_not_mask_denied() -> None:
    store = _FakeStore(fail_append=True)
    use_case = CreateWorkspace(
        store=store,  # type: ignore[arg-type]
        may_create=lambda _actor: False,
    )
    with pytest.raises(WorkspaceCreateDeniedError):
        use_case.execute(
            actor_user_id="u1",
            payload={"workspace_id": "ws_x", "name": "Name"},
        )
