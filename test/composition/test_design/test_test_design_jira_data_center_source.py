"""Jira Data Center Test Design source specifics, through the composed registry (#353)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import (
    InsufficientEvidenceError,
    SourceNotConnectedError,
    SourceReauthorizationRequiredError,
)
from composition import container as composition_container
from composition.test_design.errors import (
    TestDesignUnavailableError,
    TestDesignValidationError,
)
from composition.test_design.facade import (
    CreateTestDesignDraftRequest,
    PatchTestDesignDraftRequest,
    SourceLocatorView,
)
from composition.test_design.sources import TestDesignSource, TestDesignSourceRegistry
from domain.errors import (
    ConnectorError,
    ConnectorNetworkError,
    ConnectorRateLimitError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from domain.knowledge import SourceDocument, SourceLocator
from infrastructure.config import Settings, load_settings
from infrastructure.connectors.jira.errors import JiraPaginationError, JiraRateLimitError
from test.composition.jira.jira_fakes import dc_settings
from test.composition.test_design.test_design_fakes import build_fake_facade

AC_FIELD = "customfield_10200"
PAYLOAD_SENTINEL = "RAW-PAYLOAD-SENTINEL"


class FakeIssueClient:
    """Serves one issue payload; counts requests; raises ``error`` when set."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.error: Exception | None = None
        self.fields: dict[str, object] = {
            "summary": "Login",
            "description": "Users log in with *email*.",
            "updated": "2026-09-14T12:00:00.000+0000",
            AC_FIELD: "Lockout after 5 attempts.",
        }
        self.issue_id = "10001"
        self.key: str | None = None

    def get_issue(self, key: str, fields: Sequence[str]) -> Mapping[str, object]:
        self.calls.append((key, tuple(fields)))
        if self.error is not None:
            raise self.error
        return {
            "id": self.issue_id,
            "key": self.key or key,
            "fields": {name: value for name, value in self.fields.items() if name in fields},
        }


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.client = FakeIssueClient()
        self.settings: Settings = dc_settings(load_settings(), tmp_path)
        assert self.settings.jira_data_center is not None
        self.settings = replace(
            self.settings,
            jira_data_center=replace(
                self.settings.jira_data_center, acceptance_criteria_field=AC_FIELD
            ),
            jira_dc_acceptance_criteria_field=AC_FIELD,
        )
        self.workspace_id = (
            self.settings.document_catalog.workspace_id or "ws_a"
        )
        self.client_builds = 0

    def with_dc(self, **changes: object) -> Env:
        assert self.settings.jira_data_center is not None
        top_level: dict[str, object] = {}
        if "acceptance_criteria_field" in changes:
            top_level["jira_dc_acceptance_criteria_field"] = changes[
                "acceptance_criteria_field"
            ]
        self.settings = replace(
            self.settings,
            jira_data_center=replace(self.settings.jira_data_center, **changes),  # type: ignore[arg-type]
            **top_level,  # type: ignore[arg-type]
        )
        if "token" in changes and changes["token"] is None:
            self._clear_hub_credential()
        return self

    def _clear_hub_credential(self) -> None:
        from infrastructure.connectors.jira.sql_data_center_credentials import (
            SqlJiraDataCenterCredentialStore,
        )
        from infrastructure.providers.secret_crypto import SecretCrypto

        path = self.settings.document_catalog.sql_path
        assert path is not None
        vault = self.settings.credential_vault
        assert vault.master_key is not None and vault.key_version is not None
        SqlJiraDataCenterCredentialStore(
            path,
            crypto=SecretCrypto(
                master_key=vault.master_key, key_version=vault.key_version
            ),
        ).clear(self.workspace_id)

    def select(self, *project_keys: str) -> Env:
        from infrastructure.connectors.jira.sql_data_center_credentials import (
            SqlJiraDataCenterCredentialStore,
        )
        from infrastructure.providers.secret_crypto import SecretCrypto

        path = self.settings.document_catalog.sql_path
        assert path is not None
        vault = self.settings.credential_vault
        assert vault.master_key is not None and vault.key_version is not None
        store = SqlJiraDataCenterCredentialStore(
            path,
            crypto=SecretCrypto(
                master_key=vault.master_key, key_version=vault.key_version
            ),
        )
        current = store.load(self.workspace_id)
        assert current is not None
        secrets = store.reveal(self.workspace_id)
        assert secrets is not None
        from domain.jira.data_center_credentials import JiraDataCenterCredential

        store.save(
            self.workspace_id,
            JiraDataCenterCredential(
                credential_type=current.credential_type,
                configured_instance_id=current.configured_instance_id,
                connector_id=current.connector_id,
                access_token=secrets.access_token,
                refresh_token=secrets.refresh_token,
                pat=secrets.pat,
                access_token_expires_at=current.access_token_expires_at,
                account_name=current.account_name,
                site=current.site,
                project_keys=project_keys,
                last_synced_at=current.last_synced_at,
                last_sync_new=current.last_sync_new,
                last_sync_updated=current.last_sync_updated,
                last_sync_unchanged=current.last_sync_unchanged,
                last_sync_removed=current.last_sync_removed,
                last_sync_failed=current.last_sync_failed,
                reauthorization_required=current.reauthorization_required,
            ),
        )
        return self

    def registry(self) -> TestDesignSourceRegistry:
        def factory(_base_url: str, _token: str) -> FakeIssueClient:
            self.client_builds += 1
            return self.client

        return composition_container.build_test_design_sources(
            self.settings,
            workspace_id=self.workspace_id,
            jira_dc_client_factory=factory,
        )

    def source(self) -> TestDesignSource:
        return self.registry().resolve("jira")

    def fetch(self, locator: str = "ENG-7") -> SourceDocument:
        return self.source().reader().fetch(SourceLocator("jira", locator))


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


# Registration and readiness


def test_source_is_not_registered_when_workspace_edition_unset(env: Env) -> None:
    from domain.jira.workspace_config import WorkspaceJiraConfig
    from infrastructure.connectors.jira.sql_workspace_config import (
        SqlWorkspaceJiraConfigStore,
    )

    path = env.settings.document_catalog.sql_path
    assert path is not None
    store = SqlWorkspaceJiraConfigStore(path)
    existing = store.get(env.workspace_id)
    assert existing is not None
    store.save(
        WorkspaceJiraConfig(
            workspace_id=env.workspace_id,
            edition=None,
            base_url=None,
            url_provenance=None,
            version=existing.version,
        ),
        expected_version=existing.version,
    )

    with pytest.raises(TestDesignUnavailableError):
        env.registry().resolve("jira")


def test_mode_on_without_a_token_is_not_connected_and_never_calls_upstream(
    env: Env,
) -> None:
    env.with_dc(token=None)

    with pytest.raises(SourceNotConnectedError):
        env.source().reader()

    assert env.client_builds == 0
    assert env.client.calls == []


def test_reauthorization_required_refuses_without_upstream(env: Env) -> None:
    from domain.jira.data_center_credentials import JiraDataCenterCredential
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from infrastructure.providers.secret_crypto import SecretCrypto

    path = env.settings.document_catalog.sql_path
    assert path is not None
    vault = env.settings.credential_vault
    assert vault.master_key is not None and vault.key_version is not None
    store = SqlJiraDataCenterCredentialStore(
        path,
        crypto=SecretCrypto(
            master_key=vault.master_key, key_version=vault.key_version
        ),
    )
    view = store.load(env.workspace_id)
    secrets = store.reveal(env.workspace_id)
    assert view is not None and secrets is not None
    store.save(
        env.workspace_id,
        JiraDataCenterCredential(
            credential_type=view.credential_type,
            configured_instance_id=view.configured_instance_id,
            connector_id=view.connector_id,
            access_token=secrets.access_token,
            refresh_token=secrets.refresh_token,
            pat=secrets.pat,
            access_token_expires_at=view.access_token_expires_at,
            account_name=view.account_name,
            site=view.site,
            project_keys=view.project_keys,
            last_synced_at=view.last_synced_at,
            last_sync_new=view.last_sync_new,
            last_sync_updated=view.last_sync_updated,
            last_sync_unchanged=view.last_sync_unchanged,
            last_sync_removed=view.last_sync_removed,
            last_sync_failed=view.last_sync_failed,
            reauthorization_required=True,
        ),
    )

    with pytest.raises(SourceReauthorizationRequiredError):
        env.source().reader()

    assert env.client.calls == []


def test_reauthorization_cleared_on_successful_fetch(env: Env) -> None:
    from domain.jira.data_center_credentials import JiraDataCenterCredential
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from infrastructure.providers.secret_crypto import SecretCrypto

    path = env.settings.document_catalog.sql_path
    assert path is not None
    vault = env.settings.credential_vault
    assert vault.master_key is not None and vault.key_version is not None
    store = SqlJiraDataCenterCredentialStore(
        path,
        crypto=SecretCrypto(
            master_key=vault.master_key, key_version=vault.key_version
        ),
    )
    view = store.load(env.workspace_id)
    secrets = store.reveal(env.workspace_id)
    assert view is not None and secrets is not None
    store.save(
        env.workspace_id,
        JiraDataCenterCredential(
            credential_type=view.credential_type,
            configured_instance_id=view.configured_instance_id,
            connector_id=view.connector_id,
            access_token=secrets.access_token,
            refresh_token=secrets.refresh_token,
            pat=secrets.pat,
            access_token_expires_at=view.access_token_expires_at,
            account_name=view.account_name,
            site=view.site,
            project_keys=view.project_keys,
            last_synced_at=view.last_synced_at,
            last_sync_new=view.last_sync_new,
            last_sync_updated=view.last_sync_updated,
            last_sync_unchanged=view.last_sync_unchanged,
            last_sync_removed=view.last_sync_removed,
            last_sync_failed=view.last_sync_failed,
            reauthorization_required=False,
        ),
    )

    env.fetch("ENG-7")
    assert env.client.calls
    refreshed = store.load(env.workspace_id)
    assert refreshed is not None
    assert refreshed.reauthorization_required is False


def test_hub_marks_reauthorization_when_upstream_rejects(env: Env) -> None:
    from domain.errors import ConnectorAuthError
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from infrastructure.providers.secret_crypto import SecretCrypto

    env.client.error = ConnectorAuthError("rejected")

    with pytest.raises(SourceReauthorizationRequiredError):
        env.fetch("ENG-7")

    path = env.settings.document_catalog.sql_path
    assert path is not None
    vault = env.settings.credential_vault
    assert vault.master_key is not None and vault.key_version is not None
    view = SqlJiraDataCenterCredentialStore(
        path,
        crypto=SecretCrypto(
            master_key=vault.master_key, key_version=vault.key_version
        ),
    ).load(env.workspace_id)
    assert view is not None
    assert view.reauthorization_required is True
    assert env.client.calls


def test_expired_oauth_access_token_refreshes_without_wiping_refresh_token(
    tmp_path: Path,
) -> None:
    from dataclasses import replace as dc_replace

    from composition.test_design.jira_data_center_source import (
        build_jira_data_center_test_design_source,
    )
    from domain.jira.data_center_credentials import JiraDataCenterCredential
    from infrastructure.config import (
        CredentialVaultSettings,
        JiraDataCenterOAuthSettings,
    )
    from infrastructure.connectors.jira.data_center import configured_instance_id
    from infrastructure.connectors.jira.data_center_oauth import (
        JiraDataCenterOAuthGrant as GatewayGrant,
    )
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from infrastructure.providers.secret_crypto import SecretCrypto
    from test.composition.jira.jira_fakes import DC_BASE_URL, dc_settings

    settings = dc_settings(load_settings(), tmp_path, token=None)
    settings = dc_replace(
        settings,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32, key_version=1
        ),
        jira_data_center=dc_replace(
            settings.jira_data_center,  # type: ignore[arg-type]
            oauth=JiraDataCenterOAuthSettings(
                client_id="dc-client",
                client_secret="dc-client-secret",
                redirect_uri=(
                    "http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback"
                ),
            ),
        ),
    )
    workspace_id = settings.document_catalog.workspace_id or "ws_a"
    path = settings.document_catalog.sql_path
    assert path is not None
    crypto = SecretCrypto(master_key=b"\x42" * 32, key_version=1)
    store = SqlJiraDataCenterCredentialStore(path, crypto=crypto)
    store.save(
        workspace_id,
        JiraDataCenterCredential(
            credential_type="oauth",
            configured_instance_id=configured_instance_id(DC_BASE_URL),
            connector_id="jira_dc_conn_1",
            access_token="dc-oauth-access-0",
            refresh_token="dc-oauth-refresh-0",
            pat=None,
            access_token_expires_at=0.0,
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
    client = FakeIssueClient()
    refresh_calls: list[str] = []

    class _Gateway:
        def refresh(self, refresh_token: str) -> GatewayGrant:
            refresh_calls.append(refresh_token)
            return GatewayGrant(
                access_token="dc-oauth-access-1",
                refresh_token="dc-oauth-refresh-1",
                expires_in=3600,
            )

    from composition.jira.data_center_hub import bound_hub_credential_store

    source = build_jira_data_center_test_design_source(
        settings=settings,
        base_url=DC_BASE_URL,
        credential_store_provider=lambda: bound_hub_credential_store(
            settings, workspace_id=workspace_id, credential_store=store
        ),
        client_factory=lambda _url, _token: client,
        oauth_gateway=_Gateway(),
    )
    document = source.reader().fetch(SourceLocator("jira", "ENG-7"))

    assert "Login" in document.content
    assert refresh_calls == ["dc-oauth-refresh-0"]
    secrets = store.reveal(workspace_id)
    assert secrets is not None
    assert secrets.access_token == "dc-oauth-access-1"
    assert secrets.refresh_token == "dc-oauth-refresh-1"
    view = store.load(workspace_id)
    assert view is not None
    assert view.reauthorization_required is False
    assert view.has_secret is True

# Locator security


@pytest.mark.parametrize(
    "locator",
    [
        "https://jira.example.com.attacker.com/jira/browse/ENG-7",
        "https://attacker.com/jira/browse/ENG-7",
        "https://jira.example.com@attacker.com/jira/browse/ENG-7",
        "https://user:pass@jira.example.com/jira/browse/ENG-7",
        "http://jira.example.com/jira/browse/ENG-7",
        "https://jira.example.com:8443/jira/browse/ENG-7",
        "https://jira.example.com/browse/ENG-7",
        "https://jira.example.com/jira-evil/browse/ENG-7",
        "https://jira.example.com/other/jira/browse/ENG-7",
        "https://jira.example.com/jira/../browse/ENG-7",
        "https://jira.example.com/jira/./browse/ENG-7",
        "https://jira.example.com/jira//browse/ENG-7",
        "https://jira.example.com/jira/browse/ENG%2D7",
        "https://jira.example.com/jira/browse/../ENG-7",
        "https://jira.example.com/jira/browse/ENG-7/",
        "https://jira.example.com/jira/browse/ENG-7/extra",
        "https://jira.example.com/jira/browse/ENG-7?focusedCommentId=1",
        "https://jira.example.com/jira/browse/ENG-7#comment",
        "https://jira.example.com/jira/projects/ENG/issues/ENG-7",
        "https://jira.exa\tmple.com/jira/browse/ENG-7",
        "ftp://jira.example.com/jira/browse/ENG-7",
        "ENG-07",
        "E-7",
        "ENG-0",
        "ENG 7",
    ],
)
def test_malformed_or_foreign_locators_are_rejected(env: Env, locator: str) -> None:
    with pytest.raises(TestDesignValidationError):
        env.source().canonicalize(locator)


@pytest.mark.parametrize(
    "locator",
    [
        "https://JIRA.EXAMPLE.COM/jira/browse/ENG-7",
        "https://jira.example.com./jira/browse/ENG-7",
        "https://jira.example.com:443/jira/browse/ENG-7",
        "https://jira.example.com/jira/browse/eng-7",
    ],
)
def test_equivalent_browse_urls_of_the_configured_instance_are_accepted(
    env: Env, locator: str
) -> None:
    assert env.source().canonicalize(locator) == "ENG-7"


# Canonicalization vs chat extraction


def test_canonicalize_accepts_any_valid_key_regardless_of_hub_selection(
    env: Env,
) -> None:
    assert env.source().canonicalize("OPS-3") == "OPS-3"
    env.select("ENG")
    assert env.source().canonicalize("OPS-3") == "OPS-3"


def test_extraction_only_takes_bare_keys_from_selected_projects(env: Env) -> None:
    env.select("ENG")
    source = env.source()

    assert source.extract_locator("Design tests for OPS-3") is None
    assert source.extract_locator("Design tests for ENG-7 please") == "ENG-7"
    assert source.extract_locator("Design tests for UTF-8 handling") is None


def test_lowercase_keys_of_selected_projects_are_extracted_uppercased(env: Env) -> None:
    env.select("ENG")
    source = env.source()

    assert source.extract_locator("start test design eng-7") == "ENG-7"
    assert source.extract_locator("start test design ops-3") is None
    assert source.extract_locator("Design tests for utf-8 handling") is None


def test_without_a_saved_selection_no_bare_key_is_extracted(env: Env) -> None:
    assert env.source().extract_locator("Design tests for ENG-7") is None


def test_configured_browse_urls_are_extracted_regardless_of_selection(
    env: Env,
) -> None:
    env.select("ENG")

    assert (
        env.source().extract_locator(
            "Design tests for https://jira.example.com/jira/browse/OPS-3."
        )
        == "OPS-3"
    )


def test_canonicalize_touches_no_state_client_or_credentials(env: Env) -> None:
    class _ExplodingStore:
        def load(self) -> None:
            raise AssertionError("canonicalize must not read state")

        def mutate(self, _mutator: object) -> None:
            raise AssertionError("canonicalize must not write state")

    reads = 0
    dc = env.settings.jira_data_center

    def provider():  # noqa: ANN202
        nonlocal reads
        reads += 1
        return dc

    source = composition_container.build_test_design_sources(
        env.settings,
        workspace_id=env.workspace_id,
        jira_dc_client_factory=lambda *_: pytest.fail("no client in canonicalize"),
        jira_dc_settings_provider=provider,
    ).resolve("jira")

    assert source.canonicalize("eng-7") == "ENG-7"
    assert source.canonicalize("https://jira.example.com/jira/browse/ENG-7") == "ENG-7"


# Evidence model


def test_evidence_orders_summary_description_then_acceptance_criteria(env: Env) -> None:
    document = env.fetch()

    assert document.content == (
        "# ENG-7: Login\n\n"
        "## Description\n\nUsers log in with **email**.\n\n"
        "## Acceptance criteria\n\nLockout after 5 attempts."
    )
    assert document.reference.source_id == "issue:10001"
    assert document.reference.source_type == "jira"
    assert document.metadata.title == "ENG-7: Login"
    assert document.metadata.extra["revision"] == "2026-09-14T12:00:00.000+0000"
    assert env.client.calls == [
        ("ENG-7", ("summary", "description", "updated", AC_FIELD))
    ]


def test_unset_acceptance_criteria_field_is_not_requested(env: Env) -> None:
    env.with_dc(acceptance_criteria_field=None)

    document = env.fetch()

    assert "Acceptance criteria" not in document.content
    assert env.client.calls == [("ENG-7", ("summary", "description", "updated"))]


def test_missing_description_still_uses_acceptance_criteria(env: Env) -> None:
    env.client.fields["description"] = None

    document = env.fetch()

    assert document.content == (
        "# ENG-7: Login\n\n## Acceptance criteria\n\nLockout after 5 attempts."
    )


@pytest.mark.parametrize(
    "value",
    [None, {"value": PAYLOAD_SENTINEL}, [PAYLOAD_SENTINEL], 42],
    ids=["null", "select-option", "list", "number"],
)
def test_absent_or_non_text_acceptance_criteria_are_omitted(
    env: Env, value: object
) -> None:
    env.client.fields[AC_FIELD] = value

    document = env.fetch()

    assert "Acceptance criteria" not in document.content
    assert PAYLOAD_SENTINEL not in repr(document)


def test_missing_acceptance_criteria_field_is_omitted(env: Env) -> None:
    del env.client.fields[AC_FIELD]

    assert "Acceptance criteria" not in env.fetch().content


def test_long_wiki_description_is_not_truncated(env: Env) -> None:
    body = "w" * 12_000
    env.client.fields["description"] = body
    env.client.fields[AC_FIELD] = None

    document = env.fetch()

    assert body in document.content
    assert "[Evidence truncated" not in document.content


def test_summary_alone_is_insufficient_evidence(env: Env) -> None:
    env.client.fields["description"] = "   "
    env.client.fields[AC_FIELD] = None

    with pytest.raises(InsufficientEvidenceError):
        env.fetch()


@pytest.mark.parametrize(
    "arrange",
    [
        lambda c: c.fields.__setitem__("summary", "  "),
        lambda c: c.fields.__setitem__("description", {"type": "doc"}),
        lambda c: setattr(c, "issue_id", "ENG-7"),
        lambda c: setattr(c, "key", "OPS-9"),
    ],
    ids=["blank-summary", "non-text-description", "non-digit-id", "moved-key"],
)
def test_malformed_or_mismatched_issue_is_a_validation_error(
    env: Env, arrange
) -> None:
    arrange(env.client)

    with pytest.raises(TestDesignValidationError):
        env.fetch()


def test_revision_only_change_keeps_confirm_succeeding(
    env: Env, tmp_path: Path
) -> None:
    facade = build_fake_facade(tmp_path, sources=env.registry())
    draft = facade.create_draft(
        CreateTestDesignDraftRequest(
            conversation_id="conv-jira",
            source_locator=SourceLocatorView(provider="jira", locator="ENG-7"),
        )
    )
    patched = facade.patch_draft(
        draft.draft_id,
        PatchTestDesignDraftRequest(
            expected_version=draft.version,
            candidates=tuple(
                replace(item, selected=index == 0)
                for index, item in enumerate(draft.candidates)
            ),
        ),
    )
    env.client.fields["updated"] = "2026-09-15T08:00:00.000+0000"

    confirmed = facade.confirm_draft(patched.draft_id, expected_version=patched.version)

    assert confirmed.status == "ready"


# Transport failures stay neutral


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (JiraRateLimitError(30), ConnectorRateLimitError),
        (ConnectorTimeoutError("The Jira request timed out."), ConnectorTimeoutError),
        (ConnectorNetworkError("The Jira network request failed."), ConnectorNetworkError),
        (JiraPaginationError(), ConnectorUnavailableError),
        (ConnectorUnavailableError("Jira is temporarily unavailable."), ConnectorUnavailableError),
        (ConnectorError("The Jira request failed."), ConnectorError),
    ],
)
def test_transport_failures_surface_as_neutral_base_errors_without_a_cause(
    env: Env, raised: Exception, expected: type[Exception]
) -> None:
    env.client.error = raised

    with pytest.raises(expected) as caught:
        env.fetch()

    assert type(caught.value) is expected
    assert "jira" not in str(caught.value).casefold()
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert caught.value.__suppress_context__ is True
