"""Edition harnesses for work-item configuration discovery (#410).

Each harness seeds a real Hub workspace (edition row, credentials, project
selection) for ``ws_a`` and ``ws_b`` over SQLite and builds the production use
case with a scripted client factory, so no network call can happen.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol

import pytest

from application.work_items.discover import DiscoverWorkItemConfiguration
from application.work_items.models import WorkItemCaller
from composition.jira.work_item_config import build_work_item_config_discovery
from domain.errors import ConnectorAuthError
from infrastructure.config import Settings, load_settings
from infrastructure.connectors.jira.client import HttpJiraClient
from infrastructure.connectors.jira.data_center import (
    HttpJiraDataCenterClient,
    configured_instance_id,
)
from test.composition.jira.jira_fakes import (
    ACME,
    BETA,
    FakeGateway,
    connection,
    dc_settings,
    jira_settings,
    seed_workspace_edition,
    stores,
)
from test.composition.work_item_config_contract.scripted_jira import ScriptedJira

WS_A, WS_B, WS_C = "ws_a", "ws_b", "ws_c"
USER = "usr_1"
TOKEN_A = "SENTINEL-TOKEN-A-7f3a9c"
TOKEN_B = "SENTINEL-TOKEN-B-1d2e3f"
DC_URL_A = "https://jira-a.example.com/jira"
DC_URL_B = "https://jira-b.example.com/jira"


def _refuse_construction(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("contract tests must not build a real Jira HTTP client")


class _Memberships:
    def __init__(self, members: dict[str, set[str]]) -> None:
        self._members = members

    def get_membership(self, user_id: str, workspace_id: str):  # noqa: ANN201
        if user_id in self._members.get(workspace_id, set()):
            return SimpleNamespace(status="active")
        return None


class WorkItemConfigHarness(Protocol):
    edition: str
    project_a: str
    project_b: str
    jira_a: ScriptedJira
    jira_b: ScriptedJira

    def use_case(self, workspace_id: str = WS_A) -> DiscoverWorkItemConfiguration: ...

    def caller(self, workspace_id: str = WS_A, user_id: str = USER) -> WorkItemCaller: ...

    def disconnect(self) -> None: ...

    def reject_auth(self) -> None: ...


@dataclass
class _Base:
    edition: str
    settings: Settings
    memberships: _Memberships
    jira_a: ScriptedJira
    jira_b: ScriptedJira
    project_a: str = "ENG"
    project_b: str = "OPS"

    def caller(self, workspace_id: str = WS_A, user_id: str = USER) -> WorkItemCaller:
        return WorkItemCaller(workspace_id=workspace_id, user_id=user_id)


class CloudHarness(_Base):
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(HttpJiraClient, "__init__", _refuse_construction)
        settings = replace(
            jira_settings(load_settings(), tmp_path), jira_data_center=None
        )
        super().__init__(
            edition="cloud",
            settings=settings,
            memberships=_Memberships({WS_A: {USER}, WS_B: {USER}, WS_C: {USER}}),
            jira_a=ScriptedJira("cloud"),
            jira_b=ScriptedJira("cloud"),
        )
        from infrastructure.connectors.jira.sql_oauth import SqlJiraOAuthGrantStore

        path = settings.document_catalog.sql_path
        assert path is not None
        self._grants = SqlJiraOAuthGrantStore(path)
        seed_workspace_edition(settings, edition="cloud", workspace_id=WS_B)
        _, store_a = stores(settings, workspace_id=WS_A)
        store_a.save(connection(access_token=TOKEN_A, site=ACME, project_keys=("ENG",)))
        self._grants.save(
            WS_B, connection(access_token=TOKEN_B, site=BETA, project_keys=("OPS",))
        )
        self._by_site = {ACME.cloud_id: self.jira_a, BETA.cloud_id: self.jira_b}
        self.gateway = FakeGateway()

    def use_case(self, workspace_id: str = WS_A) -> DiscoverWorkItemConfiguration:
        from composition.jira.cloud import WorkspaceBoundJiraGrantStore

        return build_work_item_config_discovery(
            self.settings,
            workspace_id,
            memberships=self.memberships,  # type: ignore[arg-type]
            cloud_connection_store=WorkspaceBoundJiraGrantStore(self._grants, workspace_id),
            cloud_gateway=self.gateway,
            cloud_client_factory=lambda _token, cloud_id: self._by_site[cloud_id],
        )

    def disconnect(self) -> None:
        self._grants.clear(WS_A)

    def reject_auth(self) -> None:
        self.jira_a.fail("", ConnectorAuthError("rejected"))


class DataCenterHarness(_Base):
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(HttpJiraDataCenterClient, "__init__", _refuse_construction)
        settings = dc_settings(load_settings(), tmp_path, base_url=DC_URL_A, token=None)
        super().__init__(
            edition="data_center",
            settings=settings,
            memberships=_Memberships({WS_A: {USER}, WS_B: {USER}, WS_C: {USER}}),
            jira_a=ScriptedJira("data_center"),
            jira_b=ScriptedJira("data_center"),
        )
        seed_workspace_edition(
            settings,
            edition="data_center",
            workspace_id=WS_B,
            base_url=DC_URL_B,
            url_provenance="hub_admin",
        )
        self._save(WS_A, DC_URL_A, TOKEN_A, ("ENG",))
        self._save(WS_B, DC_URL_B, TOKEN_B, ("OPS",))
        self._by_token = {TOKEN_A: self.jira_a, TOKEN_B: self.jira_b}

    def _vault(self):  # noqa: ANN202
        from infrastructure.connectors.jira.sql_data_center_credentials import (
            SqlJiraDataCenterCredentialStore,
        )
        from infrastructure.providers.secret_crypto import SecretCrypto

        path = self.settings.document_catalog.sql_path
        vault = self.settings.credential_vault
        assert path is not None and vault.master_key is not None
        assert vault.key_version is not None
        return SqlJiraDataCenterCredentialStore(
            path,
            crypto=SecretCrypto(master_key=vault.master_key, key_version=vault.key_version),
        )

    def _save(
        self, workspace_id: str, base_url: str, token: str, project_keys: tuple[str, ...]
    ) -> None:
        from domain.jira.data_center_credentials import JiraDataCenterCredential

        self._vault().save(
            workspace_id,
            JiraDataCenterCredential(
                credential_type="pat",
                configured_instance_id=configured_instance_id(base_url),
                connector_id=f"conn_{workspace_id}",
                access_token=None,
                refresh_token=None,
                pat=token,
                access_token_expires_at=None,
                account_name="Ada",
                site=None,
                project_keys=project_keys,
                last_synced_at=None,
                last_sync_new=None,
                last_sync_updated=None,
                last_sync_unchanged=None,
                last_sync_removed=None,
                last_sync_failed=None,
                reauthorization_required=False,
            ),
        )

    def use_case(self, workspace_id: str = WS_A) -> DiscoverWorkItemConfiguration:
        return build_work_item_config_discovery(
            self.settings,
            workspace_id,
            memberships=self.memberships,  # type: ignore[arg-type]
            dc_credential_store=self._vault(),
            dc_client_factory=lambda _base_url, token: self._by_token[token],
        )

    def disconnect(self) -> None:
        self._vault().clear(WS_A)

    def reject_auth(self) -> None:
        self.jira_a.fail("", ConnectorAuthError("rejected"))
