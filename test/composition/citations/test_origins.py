"""Per-workspace TrustedCitationOrigins builder (#697 findings 6–7)."""

from __future__ import annotations

from application.citations.url_policy import TrustedOrigin
from composition.citations.origins import build_trusted_citation_origins
from composition.citations.url_policy import DefaultCitationUrlPolicy
from domain.jira.workspace_config import WorkspaceJiraConfig


def test_includes_github_and_public_base() -> None:
    origins = build_trusted_citation_origins(
        github_web_bases=("https://github.com",),
        public_base_url="https://app.example.com/",
    )
    assert TrustedOrigin("https", "github.com") in origins
    assert TrustedOrigin("https", "app.example.com") in origins


def test_jira_cloud_site_bases_https_only() -> None:
    origins = build_trusted_citation_origins(
        jira_site_bases=(
            "https://acme.atlassian.net",
            "http://insecure.example.com",
        )
    )
    assert TrustedOrigin("https", "acme.atlassian.net") in origins
    assert TrustedOrigin("http", "insecure.example.com") not in origins


def test_jira_dc_https_base_included() -> None:
    config = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.corp.example",
        url_provenance="hub_admin",
        version=1,
    )
    origins = build_trusted_citation_origins(jira_config=config)
    assert TrustedOrigin("https", "jira.corp.example") in origins


def test_jira_dc_http_only_when_grandfathered() -> None:
    grandfathered = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="data_center",
        base_url="http://jira.legacy.example",
        url_provenance="legacy_http_grandfathered",
        version=1,
    )
    origins = build_trusted_citation_origins(jira_config=grandfathered)
    assert TrustedOrigin("http", "jira.legacy.example") in origins

    # Non-grandfathered http must not reach WorkspaceJiraConfig.__post_init__.
    # Builder still refuses http when provenance is not grandfathered if a
    # pre-normalized row somehow arrives — simulate via cloud site path instead.
    origins_cloud_http = build_trusted_citation_origins(
        jira_site_bases=("http://jira.legacy.example",)
    )
    assert TrustedOrigin("http", "jira.legacy.example") not in origins_cloud_http


def test_workspace_a_origins_do_not_allow_workspace_b_host() -> None:
    policy = DefaultCitationUrlPolicy()
    origins_a = build_trusted_citation_origins(
        github_web_bases=("https://github.com",),
        jira_config=WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira-a.example",
            url_provenance="hub_admin",
            version=1,
        ),
    )
    origins_b = build_trusted_citation_origins(
        jira_config=WorkspaceJiraConfig(
            workspace_id="ws_b",
            edition="data_center",
            base_url="https://jira-b.example",
            url_provenance="hub_admin",
            version=1,
        ),
    )
    assert (
        policy.evaluate(
            "https://jira-b.example/browse/X-1", trusted_origins=origins_a
        ).allowed
        is False
    )
    assert (
        policy.evaluate(
            "https://jira-a.example/browse/X-1", trusted_origins=origins_b
        ).allowed
        is False
    )
    assert (
        policy.evaluate(
            "https://jira-a.example/browse/X-1", trusted_origins=origins_a
        ).allowed
        is True
    )


def test_github_origin_does_not_allow_jira_uri() -> None:
    policy = DefaultCitationUrlPolicy()
    origins = build_trusted_citation_origins(
        github_web_bases=("https://github.com",),
    )
    assert (
        policy.evaluate(
            "https://acme.atlassian.net/browse/A-1", trusted_origins=origins
        ).allowed
        is False
    )


def test_omits_public_base_when_unset() -> None:
    origins = build_trusted_citation_origins(
        github_web_bases=("https://github.com",),
        public_base_url=None,
    )
    assert len(origins) == 1
    assert TrustedOrigin("https", "github.com") in origins


def test_skips_invalid_port_on_jira_dc_base() -> None:
    from composition.citations.url_policy import parse_trusted_origin

    assert parse_trusted_origin("https://jira.corp.example:99999") is None
    # Builder must not raise when a base fails origin parse.
    origins = build_trusted_citation_origins(
        github_web_bases=("https://github.com:abc",),
        public_base_url="https://app.example.com:99999",
    )
    assert len(origins) == 0
