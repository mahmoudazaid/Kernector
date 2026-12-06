"""Jira Data Center contract harness over the production source composition."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from composition import container as composition_container
from composition.test_design.sources import TestDesignSource
from domain.errors import ConnectorAuthError, ConnectorNotFoundError
from infrastructure.config import JiraDataCenterSettings, Settings, load_settings
from infrastructure.connectors.jira.data_center import HttpJiraDataCenterClient
from infrastructure.connectors.jira.data_center_state import (
    JiraDataCenterState,
    JiraDataCenterStateStore,
)
from test.composition.jira.jira_fakes import DC_BASE_URL, dc_settings

SENTINEL_TOKEN = "SENTINEL-TOKEN-dc-7f3a9c"


def _refuse_construction(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("contract tests must not build a real Jira HTTP client")


class _ScriptedIssueClient:
    def __init__(self, harness: JiraDataCenterContractHarness) -> None:
        self._harness = harness

    def get_issue(self, key: str, fields: Sequence[str]) -> Mapping[str, object]:
        return self._harness._respond(key, fields)


class JiraDataCenterContractHarness:
    """``SourceContractHarness`` for Jira Data Center issues."""

    provider = "jira"
    source_type = "jira"
    supports_anonymous_public_read = False
    raw_locators = (
        "ENG-7",
        " eng-7 ",
        "https://jira.example.com/jira/browse/ENG-7",
    )
    canonical_locator = "ENG-7"
    invalid_locators = (
        "",
        "7",
        "acme/app#7",
        "https://other.example.com/browse/ENG-7",
    )

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(HttpJiraDataCenterClient, "__init__", _refuse_construction)
        self._settings: Settings = dc_settings(
            load_settings(), tmp_path, token=SENTINEL_TOKEN
        )
        assert self._settings.jira_data_center is not None
        self._dc: JiraDataCenterSettings = self._settings.jira_data_center
        # Hub vault credential carries project keys for bare-key extraction.
        from domain.jira.data_center_credentials import JiraDataCenterCredential
        from infrastructure.connectors.jira.data_center import configured_instance_id
        from infrastructure.connectors.jira.sql_data_center_credentials import (
            SqlJiraDataCenterCredentialStore,
        )
        from infrastructure.providers.secret_crypto import SecretCrypto

        path = self._settings.document_catalog.sql_path
        vault = self._settings.credential_vault
        assert path is not None
        assert vault.master_key is not None and vault.key_version is not None
        SqlJiraDataCenterCredentialStore(
            path,
            crypto=SecretCrypto(
                master_key=vault.master_key, key_version=vault.key_version
            ),
        ).save(
            self._settings.document_catalog.workspace_id or "ws_a",
            JiraDataCenterCredential(
                credential_type="pat",
                configured_instance_id=configured_instance_id(
                    self._dc.base_url or DC_BASE_URL
                ),
                connector_id="jira_dc_conn_1",
                access_token=None,
                refresh_token=None,
                pat=SENTINEL_TOKEN,
                access_token_expires_at=None,
                account_name="Ada",
                site=None,
                project_keys=("ENG",),
                last_synced_at=None,
                last_sync_new=None,
                last_sync_updated=None,
                last_sync_unchanged=None,
                last_sync_removed=None,
                last_sync_failed=None,
                reauthorization_required=False,
            ),
        )
        self._calls = 0
        self._description = "Acceptance criteria: login, lockout, password length."
        self._numeric_ids = {"item-1": "10001"}
        self._item_id = "10001"
        self._failure: Exception | None = None

    @property
    def upstream_calls(self) -> int:
        return self._calls

    def source(self) -> TestDesignSource:
        return composition_container.build_test_design_sources(
            self._settings,
            workspace_id=self._settings.document_catalog.workspace_id or "ws_a",
            jira_dc_client_factory=lambda _base_url, _token: _ScriptedIssueClient(self),
            jira_dc_settings_provider=lambda: self._dc,
        ).resolve(self.provider)

    def serve(self, body: str, *, item_id: str = "item-1") -> None:
        self._description = body
        self._item_id = self._numeric_ids.setdefault(
            item_id, str(10001 + len(self._numeric_ids))
        )
        self._failure = None

    def disconnect(self) -> None:
        self._dc = replace(self._dc, token=None)
        from infrastructure.connectors.jira.sql_data_center_credentials import (
            SqlJiraDataCenterCredentialStore,
        )
        from infrastructure.providers.secret_crypto import SecretCrypto

        path = self._settings.document_catalog.sql_path
        vault = self._settings.credential_vault
        assert path is not None
        assert vault.master_key is not None and vault.key_version is not None
        SqlJiraDataCenterCredentialStore(
            path,
            crypto=SecretCrypto(
                master_key=vault.master_key, key_version=vault.key_version
            ),
        ).clear(self._settings.document_catalog.workspace_id or "ws_a")

    def reject_auth(self) -> None:
        self._failure = ConnectorAuthError("The Jira credentials were rejected.")

    def fail_not_found(self) -> None:
        self._failure = ConnectorNotFoundError("The Jira resource was not found.")

    def _respond(self, key: str, fields: Sequence[str]) -> Mapping[str, object]:
        self._calls += 1
        if self._failure is not None:
            raise self._failure
        return {
            "id": self._item_id,
            "key": key,
            "fields": {
                "summary": "Login",
                "description": self._description,
                "updated": "2026-09-14T12:00:00.000+0000",
            },
        }
