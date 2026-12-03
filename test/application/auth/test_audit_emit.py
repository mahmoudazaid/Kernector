"""Application audit emit helper (#450)."""

from __future__ import annotations

import logging

import pytest

from application.auth.audit_emit import record_workspace_audit
from domain.auth.audit import AuditEvent
from domain.auth.ports import AuditEventStore


class _RecordingStore:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self.events.append(event)

    def list_for_workspace(
        self, workspace_id: str, *, limit: int = 50
    ) -> tuple[AuditEvent, ...]:
        return tuple(
            event
            for event in reversed(self.events)
            if event.workspace_id == workspace_id
        )[:limit]


class _FailingStore:
    def append(self, event: AuditEvent) -> None:
        raise RuntimeError("disk full")

    def list_for_workspace(
        self, workspace_id: str, *, limit: int = 50
    ) -> tuple[AuditEvent, ...]:
        return ()


def test_denied_foreign_probe_strips_resource_id() -> None:
    store = _RecordingStore()
    record_workspace_audit(
        store,  # type: ignore[arg-type]
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="project.deny",
        resource_kind="project",
        resource_id="proj_foreign",
        outcome="denied",
        resource_in_trusted_workspace=False,
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    assert len(store.events) == 1
    assert store.events[0].resource_id is None
    assert store.events[0].workspace_id == "ws_a"


def test_denied_local_resource_keeps_resource_id() -> None:
    store = _RecordingStore()
    record_workspace_audit(
        store,  # type: ignore[arg-type]
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="project.deny",
        resource_kind="project",
        resource_id="proj_local",
        outcome="denied",
        resource_in_trusted_workspace=True,
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    assert store.events[0].resource_id == "proj_local"


def test_no_trusted_workspace_skips_append() -> None:
    store = _RecordingStore()
    record_workspace_audit(
        store,  # type: ignore[arg-type]
        actor_user_id="user_a",
        workspace_id=None,
        action="authz.deny",
        resource_kind="workspace",
        resource_id=None,
        outcome="denied",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    assert store.events == []


def test_append_failure_is_swallowed_and_logs_action_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = _FailingStore()
    with caplog.at_level(logging.WARNING):
        record_workspace_audit(
            store,  # type: ignore[arg-type]
            actor_user_id="user_a",
            workspace_id="ws_a",
            action="connector.oauth.callback",
            resource_kind="connector",
            resource_id="google_drive",
            outcome="allowed",
            resource_in_trusted_workspace=True,
            occurred_at="2026-12-03T12:00:00+00:00",
        )
    assert "connector.oauth.callback" in caplog.text
    assert "user_a" not in caplog.text
    assert "ws_a" not in caplog.text
    assert "google_drive" not in caplog.text


def test_store_factory_failure_is_swallowed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def boom_factory() -> AuditEventStore:
        raise AttributeError("'types.SimpleNamespace' object has no attribute 'auth'")

    with caplog.at_level(logging.WARNING):
        record_workspace_audit(
            boom_factory,
            actor_user_id="user_a",
            workspace_id="ws_a",
            action="connector.oauth.start",
            resource_kind="connector",
            resource_id="github",
            outcome="allowed",
            resource_in_trusted_workspace=True,
            occurred_at="2026-12-03T12:00:00+00:00",
        )
    assert "connector.oauth.start" in caplog.text


def test_connector_success_appends_allowed() -> None:
    store = _RecordingStore()
    record_workspace_audit(
        store,  # type: ignore[arg-type]
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="connector.oauth.start",
        resource_kind="connector",
        resource_id="github",
        outcome="allowed",
        resource_in_trusted_workspace=True,
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    event = store.events[0]
    assert event.outcome == "allowed"
    assert event.action == "connector.oauth.start"
    assert event.resource_id == "github"


def _assert_is_port(store: AuditEventStore) -> None:
    """Type-check helper for Protocol satisfaction."""
    _ = store
