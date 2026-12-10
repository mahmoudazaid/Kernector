"""Connect/list failure mapping for #669 — typed Jira composition errors."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import JiraBaseUrlInvalidError, JiraTokenRejectedError
from composition.errors import (
    JiraConnectorError,
    JiraRequestRateLimitedError,
    JiraRequestTimeoutError,
    JiraUnexpectedResponseError,
    JiraUnavailableError,
    JiraUnreachableError,
)
from composition.jira.cloud import list_jira_projects, list_jira_sites
from composition.jira.data_center_hub import (
    bound_hub_credential_store,
    hub_list_projects,
    submit_hub_pat,
)
from composition.jira.request_errors import jira_request_error
from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorProtocolError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from infrastructure.config import CredentialVaultSettings, load_settings
from infrastructure.connectors.jira.errors import JiraRateLimitError
from infrastructure.connectors.jira.oauth import JiraOAuthTransportError
from infrastructure.providers.secret_crypto import SecretCrypto
from test.composition.jira.jira_fakes import (
    FakeDataCenterClient,
    FakeGateway,
    FakeJiraClient,
    connection,
    dc_settings,
    jira_settings,
    seed_workspace_edition,
    stores,
)

_WS = "ws_a"


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x42" * 32, key_version=1)


def _hub_settings(tmp_path: Path):
    base = dc_settings(load_settings(), tmp_path, token=None)
    catalog = replace(
        base.document_catalog,
        sql_path=tmp_path / "catalog.sqlite",
        workspace_id=_WS,
    )
    return replace(
        base,
        document_catalog=catalog,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
    )


@pytest.fixture
def settings(tmp_path: Path):
    settings = _hub_settings(tmp_path)
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=_WS,
        base_url="https://jira.example.com/jira",
        url_provenance="hub_admin",
    )
    return settings


@pytest.fixture(autouse=True)
def _no_real_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("tests must inject a fake Data Center client")

    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient", _refuse
    )


@pytest.mark.parametrize(
    ("upstream", "expected"),
    [
        (JiraRateLimitError(17), JiraRequestRateLimitedError),
        (JiraRateLimitError(None), JiraRequestRateLimitedError),
        (ConnectorTimeoutError("t"), JiraRequestTimeoutError),
        (ConnectorNetworkError("n"), JiraUnreachableError),
        (ConnectorUnavailableError("u"), JiraUnavailableError),
        (ConnectorProtocolError("p"), JiraUnexpectedResponseError),
        (ConnectorError("x"), JiraConnectorError),
        (ConnectorNotFoundError("404"), JiraConnectorError),
    ],
)
def test_jira_request_error_maps_typed_failures(
    upstream: Exception, expected: type
) -> None:
    mapped = jira_request_error(upstream)
    assert type(mapped) is expected
    if isinstance(mapped, JiraRequestRateLimitedError):
        assert mapped.retry_after_seconds == getattr(
            upstream, "retry_after_seconds", None
        )


def test_jira_request_error_reads_oauth_transport_failure_attribute() -> None:
    class _Transport(RuntimeError):
        def __init__(self) -> None:
            super().__init__("transport")
            self.failure = ConnectorTimeoutError("timed out")

    mapped = jira_request_error(_Transport())
    assert type(mapped) is JiraRequestTimeoutError


@pytest.mark.parametrize(
    ("upstream", "expected"),
    [
        (JiraRateLimitError(42), JiraRequestRateLimitedError),
        (JiraRateLimitError(None), JiraRequestRateLimitedError),
        (ConnectorTimeoutError("t"), JiraRequestTimeoutError),
        (ConnectorNetworkError("n"), JiraUnreachableError),
        (ConnectorUnavailableError("u"), JiraUnavailableError),
        (ConnectorProtocolError("p"), JiraUnexpectedResponseError),
        (ConnectorAuthError("bad"), JiraTokenRejectedError),
        (ConnectorNotFoundError("missing"), JiraBaseUrlInvalidError),
    ],
)
def test_submit_hub_pat_maps_probe_failures(
    settings, upstream: Exception, expected: type
) -> None:
    client = FakeDataCenterClient(myself_error=upstream)

    with pytest.raises(expected) as raised:
        submit_hub_pat(
            settings,
            workspace_id=_WS,
            pat="hub-pat-secret",
            crypto=_crypto(),
            client_factory=client.factory,
        )

    if expected is JiraRequestRateLimitedError:
        assert raised.value.retry_after_seconds == getattr(
            upstream, "retry_after_seconds", None
        )
    store = bound_hub_credential_store(
        settings, workspace_id=_WS, crypto=_crypto()
    )
    assert store.load() is None


def test_hub_list_projects_404_is_not_base_url_invalid(settings) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS,
        pat="hub-pat-secret",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    client.error = ConnectorNotFoundError("listing gone")

    with pytest.raises(JiraConnectorError) as raised:
        hub_list_projects(
            settings,
            workspace_id=_WS,
            start_at=0,
            crypto=_crypto(),
            client_factory=client.factory,
        )

    assert type(raised.value) is JiraConnectorError
    assert not isinstance(raised.value, JiraBaseUrlInvalidError)


def test_cloud_list_projects_404_is_not_base_url_invalid(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id=_WS)
    _, tokens = stores(settings)
    tokens.save(connection())
    client = FakeJiraClient(error=ConnectorNotFoundError("listing gone"))

    with pytest.raises(JiraConnectorError) as raised:
        list_jira_projects(
            settings,
            workspace_id=_WS,
            connection_store=tokens,
            gateway=FakeGateway(),
            client_factory=client.factory,
        )

    assert type(raised.value) is JiraConnectorError
    assert not isinstance(raised.value, JiraBaseUrlInvalidError)


def test_cloud_list_sites_maps_oauth_transport_failure(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id=_WS)
    _, tokens = stores(settings)
    tokens.save(connection())
    def _boom(_token: str) -> None:
        raise JiraOAuthTransportError(
            "Atlassian site lookup failed",
            failure=ConnectorTimeoutError("timed out"),
        )

    gateway = FakeGateway(on_fetch=_boom)

    with pytest.raises(JiraRequestTimeoutError):
        list_jira_sites(
            settings,
            workspace_id=_WS,
            connection_store=tokens,
            gateway=gateway,
        )


def test_cloud_token_refresh_maps_oauth_transport_failure(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id=_WS)
    _, tokens = stores(settings)
    tokens.save(connection(access_token_expires_at=0.0))
    gateway = FakeGateway(
        refresh_results=[
            JiraOAuthTransportError(
                "Atlassian OAuth request failed",
                failure=ConnectorUnavailableError("down"),
            )
        ]
    )

    with pytest.raises(JiraUnavailableError):
        list_jira_sites(
            settings,
            workspace_id=_WS,
            connection_store=tokens,
            gateway=gateway,
        )

    stored = tokens.load()
    assert stored is not None
    assert stored.reauthorization_required is False
