"""Jira Data Center OAuth 2.0 (incoming application link) with PKCE (#348).

``client_secret`` is sent only to the token endpoint — never the authorize URL,
browser redirects, logs, or error strings.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from domain.errors import ConnectorProtocolError
from infrastructure.config import JiraDataCenterOAuthSettings
from infrastructure.connectors.jira.client import map_httpx_error

_LOG = logging.getLogger(__name__)
_HTTP_TIMEOUT_SECONDS = 20.0
_REDACTED = "***"
_REJECTED_STATUSES = frozenset({400, 401, 403})


class JiraDataCenterOAuthError(RuntimeError):
    """The Data Center OAuth endpoint call failed or is not configured."""


class JiraDataCenterOAuthInvalidGrantError(JiraDataCenterOAuthError):
    """Jira rejected the code or refresh token; the workspace must reconnect."""


class JiraDataCenterOAuthTransportError(JiraDataCenterOAuthError):
    """Jira could not be reached or failed server-side; tokens unchanged."""

    def __init__(
        self, message: str, *, failure: BaseException | None = None
    ) -> None:
        super().__init__(message)
        self.failure = failure


@dataclass(frozen=True, slots=True)
class JiraDataCenterOAuthGrant:
    """Tokens from a code exchange or a rotating refresh."""

    access_token: str
    refresh_token: str | None
    expires_in: int | None = None

    def __repr__(self) -> str:
        return (
            f"JiraDataCenterOAuthGrant(access_token={_REDACTED!r}, "
            f"refresh_token={_REDACTED!r}, expires_in={self.expires_in!r})"
        )


def generate_pkce_pair() -> tuple[str, str]:
    """Return ``(code_verifier, S256 code_challenge)``."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorization_url(
    *,
    base_url: str,
    oauth: JiraDataCenterOAuthSettings,
    state: str,
    code_challenge: str,
) -> str:
    """Build the complete authorize URL (never includes ``client_secret``)."""
    root = base_url.rstrip("/")
    query = urlencode(
        {
            "client_id": oauth.client_id,
            "redirect_uri": oauth.redirect_uri,
            "response_type": "code",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{root}/rest/oauth2/latest/authorize?{query}"


class JiraDataCenterOAuthGateway:
    """httpx token exchange / refresh against ``/rest/oauth2/latest/token``."""

    def __init__(
        self,
        *,
        base_url: str,
        oauth: JiraDataCenterOAuthSettings,
        timeout: float = _HTTP_TIMEOUT_SECONDS,
        transport: object | None = None,
    ) -> None:
        import httpx

        self._base_url = base_url.rstrip("/")
        self._oauth = oauth
        self._httpx = httpx
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def __repr__(self) -> str:
        return (
            "JiraDataCenterOAuthGateway("
            f"base_url={self._base_url!r}, "
            f"client_id={self._oauth.client_id!r}, client_secret={_REDACTED!r})"
        )

    def exchange_code(self, code: str, *, code_verifier: str) -> JiraDataCenterOAuthGrant:
        return self._post_token(
            {
                "grant_type": "authorization_code",
                "client_id": self._oauth.client_id,
                "client_secret": self._oauth.client_secret,
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": self._oauth.redirect_uri,
            }
        )

    def refresh(self, refresh_token: str) -> JiraDataCenterOAuthGrant:
        return self._post_token(
            {
                "grant_type": "refresh_token",
                "client_id": self._oauth.client_id,
                "client_secret": self._oauth.client_secret,
                "refresh_token": refresh_token,
            }
        )

    def _token_url(self) -> str:
        return f"{self._base_url}/rest/oauth2/latest/token"

    def _post_token(self, body: dict[str, str]) -> JiraDataCenterOAuthGrant:
        try:
            response = self._client.post(
                self._token_url(),
                data=body,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        except self._httpx.HTTPError as exc:
            _LOG.info("Jira Data Center OAuth transport error")
            raise JiraDataCenterOAuthTransportError(
                "Jira Data Center OAuth request failed",
                failure=map_httpx_error(exc, self._httpx),
            ) from None
        if response.status_code in _REJECTED_STATUSES:
            _LOG.info(
                "Jira Data Center OAuth rejected status=%s", response.status_code
            )
            raise JiraDataCenterOAuthInvalidGrantError(
                "Jira Data Center rejected the OAuth grant"
            ) from None
        if response.status_code >= 300:
            _LOG.info(
                "Jira Data Center OAuth HTTP error status=%s", response.status_code
            )
            failure = map_httpx_error(
                self._httpx.HTTPStatusError(
                    "dc oauth token",
                    request=response.request,
                    response=response,
                ),
                self._httpx,
            )
            raise JiraDataCenterOAuthTransportError(
                "Jira Data Center OAuth request failed", failure=failure
            ) from None
        try:
            payload: Any = response.json()
        except ValueError:
            raise JiraDataCenterOAuthTransportError(
                "Jira Data Center OAuth response was not JSON",
                failure=ConnectorProtocolError("Jira returned a non-API response."),
            ) from None
        if not isinstance(payload, Mapping):
            raise JiraDataCenterOAuthTransportError(
                "Jira Data Center OAuth response was not an object",
                failure=ConnectorProtocolError("Jira returned a non-API response."),
            )
        return _grant_from_payload(payload)


def _grant_from_payload(payload: Mapping[str, object]) -> JiraDataCenterOAuthGrant:
    access = payload.get("access_token")
    refresh = payload.get("refresh_token")
    expires_in = payload.get("expires_in")
    if not isinstance(access, str) or not access:
        raise JiraDataCenterOAuthTransportError("token endpoint omitted access_token")
    expires: int | None
    if isinstance(expires_in, bool):
        expires = None
    elif isinstance(expires_in, int):
        expires = expires_in
    elif isinstance(expires_in, float):
        expires = int(expires_in)
    else:
        expires = None
    return JiraDataCenterOAuthGrant(
        access_token=access,
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        expires_in=expires,
    )
