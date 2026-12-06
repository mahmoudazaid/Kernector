"""Domain invariants for per-workspace Hub Jira configuration (#567)."""

from __future__ import annotations

import pytest

from domain.errors import DomainValidationError
from domain.jira.workspace_config import WorkspaceJiraConfig


def test_cloud_edition_rejects_base_url() -> None:
    with pytest.raises(DomainValidationError, match="base_url"):
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="cloud",
            base_url="https://jira.example.com",
            url_provenance=None,
            version=0,
        )


def test_unset_edition_allows_null_url_fields() -> None:
    config = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition=None,
        base_url=None,
        url_provenance=None,
        version=0,
    )
    assert config.edition is None
    assert config.base_url is None
    assert config.url_provenance is None


def test_data_center_requires_base_url() -> None:
    with pytest.raises(DomainValidationError, match="base_url"):
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url=None,
            url_provenance=None,
            version=0,
        )


def test_data_center_normalizes_https_trailing_slash() -> None:
    config = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.example.com/",
        url_provenance="hub_admin",
        version=0,
    )
    assert config.base_url == "https://jira.example.com"


def test_http_base_url_requires_legacy_grandfather_provenance() -> None:
    with pytest.raises(DomainValidationError, match="https"):
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="http://jira.example.com",
            url_provenance="hub_admin",
            version=0,
        )


def test_legacy_http_grandfathered_accepts_valid_http_url() -> None:
    config = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="data_center",
        base_url="http://jira.example.com/",
        url_provenance="legacy_http_grandfathered",
        version=0,
    )
    assert config.base_url == "http://jira.example.com"


def test_legacy_http_grandfathered_rejects_https_url() -> None:
    with pytest.raises(DomainValidationError, match="http"):
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com",
            url_provenance="legacy_http_grandfathered",
            version=0,
        )


def test_base_url_rejects_credentials_query_and_fragment() -> None:
    for raw in (
        "https://user:pass@jira.example.com",
        "https://jira.example.com?x=1",
        "https://jira.example.com#frag",
    ):
        with pytest.raises(DomainValidationError, match="base_url"):
            WorkspaceJiraConfig(
                workspace_id="ws_a",
                edition="data_center",
                base_url=raw,
                url_provenance=None,
                version=0,
            )
