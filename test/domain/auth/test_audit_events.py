"""Closed-field workspace audit events (#450)."""

from __future__ import annotations

import pytest

from domain.auth.audit import (
    MAX_AUDIT_RESOURCE_ID_LEN,
    AuditEventError,
    make_audit_event,
    new_audit_event_id,
)


def test_make_audit_event_builds_closed_field_row() -> None:
    event = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="connector.oauth.callback",
        resource_kind="connector",
        resource_id="jira_cloud",
        outcome="allowed",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    assert event.actor_user_id == "user_a"
    assert event.workspace_id == "ws_a"
    assert event.action == "connector.oauth.callback"
    assert event.resource_kind == "connector"
    assert event.resource_id == "jira_cloud"
    assert event.outcome == "allowed"
    assert event.occurred_at == "2026-12-03T12:00:00+00:00"
    assert event.event_id.startswith("waud_")
    assert not hasattr(event, "payload")
    assert not hasattr(event, "metadata")


def test_make_audit_event_allows_null_resource_id() -> None:
    event = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="authz.deny",
        resource_kind="project",
        resource_id=None,
        outcome="denied",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    assert event.resource_id is None


def test_make_audit_event_allows_connector_configuration_put() -> None:
    event = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="connector.configuration.put",
        resource_kind="connector",
        resource_id="jira",
        outcome="allowed",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    assert event.action == "connector.configuration.put"


def test_make_audit_event_rejects_unknown_action() -> None:
    with pytest.raises(AuditEventError, match="action"):
        make_audit_event(
            actor_user_id="user_a",
            workspace_id="ws_a",
            action="secret.dump",  # type: ignore[arg-type]
            resource_kind="workspace",
            resource_id=None,
            outcome="allowed",
            occurred_at="2026-12-03T12:00:00+00:00",
        )


def test_make_audit_event_rejects_unknown_resource_kind() -> None:
    with pytest.raises(AuditEventError, match="resource_kind"):
        make_audit_event(
            actor_user_id="user_a",
            workspace_id="ws_a",
            action="authz.deny",
            resource_kind="token",  # type: ignore[arg-type]
            resource_id=None,
            outcome="denied",
            occurred_at="2026-12-03T12:00:00+00:00",
        )


def test_make_audit_event_rejects_empty_required_ids() -> None:
    with pytest.raises(AuditEventError, match="actor_user_id"):
        make_audit_event(
            actor_user_id="",
            workspace_id="ws_a",
            action="authz.deny",
            resource_kind="workspace",
            resource_id=None,
            outcome="denied",
            occurred_at="2026-12-03T12:00:00+00:00",
        )
    with pytest.raises(AuditEventError, match="workspace_id"):
        make_audit_event(
            actor_user_id="user_a",
            workspace_id="  ",
            action="authz.deny",
            resource_kind="workspace",
            resource_id=None,
            outcome="denied",
            occurred_at="2026-12-03T12:00:00+00:00",
        )


def test_make_audit_event_rejects_overlong_resource_id() -> None:
    with pytest.raises(AuditEventError, match="resource_id"):
        make_audit_event(
            actor_user_id="user_a",
            workspace_id="ws_a",
            action="catalog.deny",
            resource_kind="document",
            resource_id="x" * (MAX_AUDIT_RESOURCE_ID_LEN + 1),
            outcome="denied",
            occurred_at="2026-12-03T12:00:00+00:00",
        )


def test_new_audit_event_id_is_opaque_and_distinct_from_rbac_prefix() -> None:
    event_id = new_audit_event_id()
    assert event_id.startswith("waud_")
    assert not event_id.startswith("aud_")
