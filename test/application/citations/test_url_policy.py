"""CitationUrlPolicy evaluate matrix (ADR 0020 D4 / #697 findings 4–6, 9)."""

from __future__ import annotations

import pytest

from application.citations.url_policy import (
    CitationUrlDecision,
    TrustedOrigin,
    TrustedOriginSet,
)
from composition.citations.url_policy import (
    DefaultCitationUrlPolicy,
    parse_trusted_origin,
)


def _origins(*urls: str) -> TrustedOriginSet:
    parsed = []
    for url in urls:
        origin = parse_trusted_origin(url)
        assert origin is not None, url
        parsed.append(origin)
    return TrustedOriginSet(origins=frozenset(parsed))


@pytest.fixture
def policy() -> DefaultCitationUrlPolicy:
    return DefaultCitationUrlPolicy()


@pytest.fixture
def github_origins() -> TrustedOriginSet:
    return _origins("https://github.com")


# --- schemes ---


@pytest.mark.parametrize(
    "uri",
    [
        "javascript:alert(1)",
        "data:text/html,hi",
        "file:///etc/passwd",
        "ftp://github.com/x",
        "vbscript:msg",
    ],
)
def test_rejects_disallowed_schemes(
    policy: DefaultCitationUrlPolicy,
    github_origins: TrustedOriginSet,
    uri: str,
) -> None:
    decision = policy.evaluate(uri, trusted_origins=github_origins)
    assert decision == CitationUrlDecision(
        allowed=False, reason="disallowed_scheme"
    )
    assert uri not in repr(decision)
    assert uri not in str(decision.reason)


@pytest.mark.parametrize(
    "uri",
    [
        "https://github.com/acme/repo",
        "http://jira.example.com/browse/ABC-1",
    ],
)
def test_allows_http_and_https_on_trusted_origin(
    policy: DefaultCitationUrlPolicy, uri: str
) -> None:
    origins = _origins("https://github.com", "http://jira.example.com")
    assert policy.evaluate(uri, trusted_origins=origins).allowed is True


# --- relative ---


def test_allows_path_absolute_relative_with_query(
    policy: DefaultCitationUrlPolicy, github_origins: TrustedOriginSet
) -> None:
    decision = policy.evaluate(
        "/citations/preview?doc=1&page=2", trusted_origins=github_origins
    )
    assert decision.allowed is True


@pytest.mark.parametrize(
    "uri",
    [
        "//evil.example/path",
        "/path\\to",
        "/path%5cto",
        "/path%5Cto",
        "/a/%2e%2e/b",
        "/a/../b",
        "/path#fragment",
        "/path%2f%2fmore",
        "/%2f%2fhost",
        "",
        "   ",
        "/path\x00",
        "/Users/alice/Documents/payroll.xlsx",
        "/home/alice/.ssh/id_rsa",
        "/var/lib/kernector/uploads/ws_a/contract.pdf",
        "/etc/passwd",
        "/preview?doc=1",
        "/open?id=1",
    ],
)
def test_rejects_unsafe_relative(
    policy: DefaultCitationUrlPolicy,
    github_origins: TrustedOriginSet,
    uri: str,
) -> None:
    decision = policy.evaluate(uri, trusted_origins=github_origins)
    assert decision.allowed is False
    assert decision.reason in {"unsafe_relative", "invalid_uri"}


def test_relative_does_not_require_origin_match(
    policy: DefaultCitationUrlPolicy,
) -> None:
    empty = TrustedOriginSet(origins=frozenset())
    assert (
        policy.evaluate("/hub/citations/open?id=1", trusted_origins=empty).allowed
        is True
    )


def test_rejects_non_numeric_and_out_of_range_ports(
    policy: DefaultCitationUrlPolicy, github_origins: TrustedOriginSet
) -> None:
    for uri in (
        "https://github.com:abc/x",
        "https://github.com:99999/x",
    ):
        decision = policy.evaluate(uri, trusted_origins=github_origins)
        assert decision == CitationUrlDecision(
            allowed=False, reason="invalid_uri"
        )
        assert "abc" not in repr(decision)
        assert "99999" not in repr(decision)


def test_parse_trusted_origin_skips_invalid_ports() -> None:
    assert parse_trusted_origin("https://jira.corp.example:99999") is None
    assert parse_trusted_origin("https://jira.corp.example:abc") is None


# --- origin canonicalize / match ---


def test_origin_match_is_case_and_default_port_insensitive(
    policy: DefaultCitationUrlPolicy,
) -> None:
    origins = _origins("https://GitHub.com:443/")
    decision = policy.evaluate(
        "HTTPS://GITHUB.COM/acme/repo", trusted_origins=origins
    )
    assert decision.allowed is True


def test_rejects_hostname_suffix_tricks(
    policy: DefaultCitationUrlPolicy,
) -> None:
    origins = _origins("https://example.com")
    decision = policy.evaluate(
        "https://evil.example.com/x", trusted_origins=origins
    )
    assert decision == CitationUrlDecision(
        allowed=False, reason="untrusted_origin"
    )


def test_rejects_userinfo(
    policy: DefaultCitationUrlPolicy, github_origins: TrustedOriginSet
) -> None:
    decision = policy.evaluate(
        "https://user:pass@github.com/acme/repo",
        trusted_origins=github_origins,
    )
    assert decision == CitationUrlDecision(
        allowed=False, reason="secret_bearing"
    )


def test_idn_hostname_matches_punycode_origin(
    policy: DefaultCitationUrlPolicy,
) -> None:
    # xn--bcher-kva.example = bücher.example
    origins = TrustedOriginSet(
        origins=frozenset(
            {
                TrustedOrigin(
                    scheme="https", hostname="xn--bcher-kva.example", port=None
                )
            }
        )
    )
    decision = policy.evaluate(
        "https://bücher.example/path", trusted_origins=origins
    )
    assert decision.allowed is True


def test_non_default_port_must_match_exactly(
    policy: DefaultCitationUrlPolicy,
) -> None:
    origins = _origins("https://jira.example.com:8443")
    assert (
        policy.evaluate(
            "https://jira.example.com:8443/browse/A-1",
            trusted_origins=origins,
        ).allowed
        is True
    )
    assert (
        policy.evaluate(
            "https://jira.example.com/browse/A-1",
            trusted_origins=origins,
        ).allowed
        is False
    )


def test_missing_origins_reject_absolute_uri(
    policy: DefaultCitationUrlPolicy,
) -> None:
    empty = TrustedOriginSet(origins=frozenset())
    decision = policy.evaluate(
        "https://github.com/acme/repo", trusted_origins=empty
    )
    assert decision == CitationUrlDecision(
        allowed=False, reason="untrusted_origin"
    )


# --- secrets ---


@pytest.mark.parametrize(
    "uri",
    [
        "https://github.com/acme?access_token=abc",
        "https://github.com/acme?api_key=abc",
        "https://github.com/acme#session_id=xyz",
        "/citations/preview?session=abc123",
        "/hub/open?password=secret",
        "https://github.com/acme/repo?oauth_token=abc",
        "https://github.com/acme/repo?id_token=abc",
        "https://github.com/acme/repo?private_token=abc",
        "https://github.com/acme/repo?session_token=abc",
        "https://github.com/acme/repo?X-Amz-Credential=AKIA/x&X-Amz-Signature=abc",
        "https://github.com/acme/repo?X-Amz-Security-Token=abc",
        "https://jira.corp.example/browse/ABC-1;jsessionid=0123456789ABCDEF",
        "/citations/preview;jsessionid=deadbeef",
    ],
)
def test_rejects_secret_bearing_uris_without_echo(
    policy: DefaultCitationUrlPolicy,
    uri: str,
) -> None:
    origins = _origins("https://github.com", "https://jira.corp.example")
    decision = policy.evaluate(uri, trusted_origins=origins)
    assert decision.allowed is False
    assert decision.reason == "secret_bearing"
    dumped = f"{decision!r}{decision.reason}"
    assert "abc" not in dumped
    assert "0123456789ABCDEF" not in dumped
    assert "deadbeef" not in dumped
    assert "secret" not in dumped.lower() or decision.reason == "secret_bearing"
    assert "token=" not in dumped
    assert uri not in dumped


@pytest.mark.parametrize(
    "uri",
    [
        "https://github.com/mahmoudazaid/Kernector/blob/main/domain/auth/authorization.py",
        "https://github.com/acme/app/blob/abc123/src/oauth/client.py",
        "https://github.com/acme/app/blob/abc123/src/session/manager.py",
        "https://github.com/acme/app/blob/abc123/unsigned/x.md",
        "https://github.com/acme/token",
        "https://github.com/oauth/session/token",
        "https://github.com/acme/path/with/token/value",
        "https://github.com/acme/docs/setup.md#token",
        "https://github.com/acme/docs/setup.md#auth",
        "https://github.com/acme/docs/setup.md#session",
        "https://github.com/acme/docs/setup.md#password",
        "https://github.com/acme/docs/setup.md#credentials",
        "https://github.com/acme/repo?author=alice",
        "https://github.com/acme/repo?tab=readme-ov-file",
        "https://github.com/acme/repo?plain=1#L10-L20",
        "https://github.com/acme/repo?focusedCommentId=10",
    ],
)
def test_allows_legitimate_paths_anchors_and_benign_query(
    policy: DefaultCitationUrlPolicy,
    github_origins: TrustedOriginSet,
    uri: str,
) -> None:
    decision = policy.evaluate(uri, trusted_origins=github_origins)
    assert decision.allowed is True


def test_decision_repr_does_not_hold_uri(
    policy: DefaultCitationUrlPolicy, github_origins: TrustedOriginSet
) -> None:
    secret_uri = "https://github.com/x?client_secret=SUPERSECRET"
    decision = policy.evaluate(secret_uri, trusted_origins=github_origins)
    assert "SUPERSECRET" not in repr(decision)
    assert "SUPERSECRET" not in str(decision)
