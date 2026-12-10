"""Jira Data Center OAuth 2.0 + PKCE gateway — httpx.MockTransport, no live calls."""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from domain.errors import ConnectorNetworkError, ConnectorUnavailableError
from infrastructure.config import JiraDataCenterOAuthSettings
from infrastructure.connectors.jira.data_center_oauth import (
    JiraDataCenterOAuthGrant,
    JiraDataCenterOAuthGateway,
    JiraDataCenterOAuthInvalidGrantError,
    JiraDataCenterOAuthTransportError,
    authorization_url,
    generate_pkce_pair,
)

CLIENT_SECRET = "dc-client-secret-value"
ACCESS = "dc-access-token-secret"
REFRESH = "dc-refresh-token-secret"
BASE = "https://jira.example.com"


def _oauth() -> JiraDataCenterOAuthSettings:
    return JiraDataCenterOAuthSettings(
        client_id="dc-cid",
        client_secret=CLIENT_SECRET,
        redirect_uri="http://localhost:3000/api/v1/connectors/jira/oauth/callback",
    )


def test_authorization_url_includes_pkce_challenge_not_client_secret() -> None:
    verifier, challenge = generate_pkce_pair()
    url = authorization_url(
        base_url=BASE,
        oauth=_oauth(),
        state="state-abc",
        code_challenge=challenge,
    )
    parts = urlsplit(url)
    assert (
        f"{parts.scheme}://{parts.netloc}{parts.path}"
        == f"{BASE}/rest/oauth2/latest/authorize"
    )
    query = parse_qs(parts.query)
    assert query["client_id"] == ["dc-cid"]
    assert query["redirect_uri"] == [
        "http://localhost:3000/api/v1/connectors/jira/oauth/callback"
    ]
    assert query["state"] == ["state-abc"]
    assert query["response_type"] == ["code"]
    assert query["code_challenge"] == [challenge]
    assert query["code_challenge_method"] == ["S256"]
    assert "client_secret" not in query
    assert CLIENT_SECRET not in url
    assert verifier


def test_generate_pkce_pair_uses_s256() -> None:
    verifier, challenge = generate_pkce_pair()
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    assert challenge == expected


def test_exchange_code_posts_form_with_verifier_and_secret() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "access_token": ACCESS,
                "refresh_token": REFRESH,
                "expires_in": 3600,
            },
        )

    gateway = JiraDataCenterOAuthGateway(
        base_url=BASE,
        oauth=_oauth(),
        transport=httpx.MockTransport(handler),
    )
    grant = gateway.exchange_code("auth-code", code_verifier="verifier-xyz")

    [request] = seen
    assert str(request.url) == f"{BASE}/rest/oauth2/latest/token"
    body = parse_qs(request.content.decode())
    assert body["grant_type"] == ["authorization_code"]
    assert body["client_id"] == ["dc-cid"]
    assert body["client_secret"] == [CLIENT_SECRET]
    assert body["code"] == ["auth-code"]
    assert body["code_verifier"] == ["verifier-xyz"]
    assert body["redirect_uri"] == [
        "http://localhost:3000/api/v1/connectors/jira/oauth/callback"
    ]
    assert grant.access_token == ACCESS
    assert grant.refresh_token == REFRESH
    assert grant.expires_in == 3600
    assert ACCESS not in repr(grant)
    assert REFRESH not in repr(grant)
    assert CLIENT_SECRET not in repr(gateway)


def test_refresh_returns_rotated_refresh_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "expires_in": 1800,
            },
        )

    gateway = JiraDataCenterOAuthGateway(
        base_url=BASE,
        oauth=_oauth(),
        transport=httpx.MockTransport(handler),
    )
    grant = gateway.refresh("old-refresh")

    [request] = seen
    body = parse_qs(request.content.decode())
    assert body["grant_type"] == ["refresh_token"]
    assert body["refresh_token"] == ["old-refresh"]
    assert body["client_secret"] == [CLIENT_SECRET]
    assert grant == JiraDataCenterOAuthGrant(
        access_token="new-access",
        refresh_token="new-refresh",
        expires_in=1800,
    )


def test_invalid_grant_raises_without_leaking_secrets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": "invalid_grant", "error_description": "bad"},
        )

    gateway = JiraDataCenterOAuthGateway(
        base_url=BASE,
        oauth=_oauth(),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(JiraDataCenterOAuthInvalidGrantError) as caught:
        gateway.exchange_code("bad", code_verifier="v")
    assert CLIENT_SECRET not in str(caught.value)
    assert ACCESS not in str(caught.value)


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("server", ConnectorUnavailableError),
        ("network", ConnectorNetworkError),
    ],
)
def test_refresh_transport_failure_carries_typed_failure(
    failure: str, expected: type
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "network":
            raise httpx.ConnectError(f"cannot reach {REFRESH}")
        return httpx.Response(503, text="unavailable")

    gateway = JiraDataCenterOAuthGateway(
        base_url=BASE,
        oauth=_oauth(),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(JiraDataCenterOAuthTransportError) as caught:
        gateway.refresh(REFRESH)

    assert caught.value.__cause__ is None
    assert isinstance(caught.value.failure, expected)
    assert REFRESH not in str(caught.value)
    assert CLIENT_SECRET not in str(caught.value)
