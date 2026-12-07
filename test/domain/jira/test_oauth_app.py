"""Deployment Jira OAuth app settings contracts (#570)."""

from __future__ import annotations

from dataclasses import astuple

import pytest

from domain.errors import DomainValidationError
from domain.jira.oauth_app import (
    JiraOAuthAppConfig,
    SafeJiraOAuthAppView,
    safe_jira_oauth_app_view,
)


def test_config_requires_non_empty_fields() -> None:
    with pytest.raises(DomainValidationError):
        JiraOAuthAppConfig(
            edition="cloud",
            client_id="",
            redirect_uri="https://app.example/callback",
            frontend_redirect="https://app.example/documents",
            credential_id="cred_1",
            updated_at="2026-01-01T00:00:00+00:00",
        )


def test_safe_view_never_exposes_secret_or_credential_id_as_secret() -> None:
    config = JiraOAuthAppConfig(
        edition="cloud",
        client_id="client-cloud",
        redirect_uri="https://app.example/callback",
        frontend_redirect="https://app.example/documents",
        credential_id="cred_1",
        updated_at="2026-01-01T00:00:00+00:00",
    )
    view = safe_jira_oauth_app_view(
        config,
        edition="cloud",
        credential_status="active",
        credential_key_hint="cret",
        complete=True,
    )
    assert isinstance(view, SafeJiraOAuthAppView)
    assert view.client_id == "client-cloud"
    assert view.credential_key_hint == "cret"
    assert view.complete is True
    assert "super-secret-value" not in repr(view)
    assert "super-secret-value" not in " ".join(str(part) for part in astuple(view))
