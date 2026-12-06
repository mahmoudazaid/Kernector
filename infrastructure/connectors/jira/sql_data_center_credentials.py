"""SQLite-backed Jira Data Center Hub credential and OAuth state stores (#452).

Secrets are encrypted with :class:`SecretCrypto`. ``load`` returns a public view;
``reveal`` / ``mutate`` decrypt for trusted composition only.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path

from domain.jira.data_center_credentials import (
    ConnectionStoreDelete,
    JiraDataCenterCredential,
    JiraDataCenterCredentialSecrets,
    JiraDataCenterCredentialView,
    JiraDataCenterOAuthConsumedTransaction,
    JiraDataCenterSite,
)
from infrastructure.catalog._connection import BUSY_TIMEOUT_MS, set_journal_mode
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id
from infrastructure.providers.secret_crypto import (
    SecretAad,
    SecretCrypto,
    SecretCryptoError,
    SecretEnvelope,
)

_PROVIDER = "jira_data_center"
_AAD_SCHEMA_VERSION = 1


def _ensure_migrations(path: Path) -> None:
    try:
        apply_migrations(path)
    except CatalogError as error:
        raise RuntimeError(
            f"could not apply catalog migrations for Jira Data Center at {path}"
        ) from error


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        set_journal_mode(connection)
    except Exception:
        connection.close()
        raise
    return connection


def _hash_nonce(nonce: str) -> str:
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _parse_project_keys(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, str) or not raw:
        return ()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(key for key in parsed if isinstance(key, str) and key.strip())


def _site_from_row(row: sqlite3.Row) -> JiraDataCenterSite | None:
    instance_id = _optional_str(row["site_instance_id"])
    site_url = _optional_str(row["site_url"])
    if instance_id is None or site_url is None:
        return None
    name = _optional_str(row["site_name"]) or site_url
    return JiraDataCenterSite(instance_id=instance_id, site_url=site_url, name=name)


def _aad(
    *,
    workspace_id: str,
    configured_instance_id: str,
    connector_id: str,
    encryption_key_version: int,
) -> SecretAad:
    return SecretAad(
        credential_id=f"{configured_instance_id}:{connector_id}",
        workspace_id=workspace_id,
        provider=_PROVIDER,
        schema_version=_AAD_SCHEMA_VERSION,
        encryption_key_version=encryption_key_version,
    )


def _pack_secrets(credential: JiraDataCenterCredential) -> bytes:
    payload = {
        "access_token": credential.access_token,
        "refresh_token": credential.refresh_token,
        "pat": credential.pat,
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _unpack_secrets(plaintext: bytes) -> JiraDataCenterCredentialSecrets:
    try:
        payload = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Jira Data Center credential decrypt failed") from error
    if not isinstance(payload, dict):
        raise RuntimeError("Jira Data Center credential decrypt failed")
    return JiraDataCenterCredentialSecrets(
        access_token=_optional_str(payload.get("access_token")),
        refresh_token=_optional_str(payload.get("refresh_token")),
        pat=_optional_str(payload.get("pat")),
    )


def _encrypt_secrets(
    crypto: SecretCrypto,
    credential: JiraDataCenterCredential,
    *,
    workspace_id: str,
) -> SecretEnvelope | None:
    if (
        credential.access_token is None
        and credential.refresh_token is None
        and credential.pat is None
    ):
        return None
    aad = _aad(
        workspace_id=workspace_id,
        configured_instance_id=credential.configured_instance_id,
        connector_id=credential.connector_id,
        encryption_key_version=crypto.key_version,
    )
    try:
        return crypto.encrypt(_pack_secrets(credential), aad=aad)
    except SecretCryptoError as error:
        raise RuntimeError("Jira Data Center credential encrypt failed") from error


def _decrypt_secrets(
    crypto: SecretCrypto,
    row: sqlite3.Row,
    *,
    workspace_id: str,
) -> JiraDataCenterCredentialSecrets:
    ciphertext = row["secret_ciphertext"]
    nonce = row["secret_nonce"]
    key_version = row["encryption_key_version"]
    if ciphertext is None or nonce is None or key_version is None:
        return JiraDataCenterCredentialSecrets()
    configured_instance_id = row["configured_instance_id"]
    connector_id = row["connector_id"]
    aad = _aad(
        workspace_id=workspace_id,
        configured_instance_id=configured_instance_id,
        connector_id=connector_id,
        encryption_key_version=int(key_version),
    )
    envelope = SecretEnvelope(
        ciphertext=bytes(ciphertext),
        nonce=bytes(nonce),
        key_version=int(key_version),
    )
    try:
        plaintext = crypto.decrypt(envelope, aad=aad)
    except SecretCryptoError as error:
        raise RuntimeError(
            "Jira Data Center credential decrypt failed (AAD or authentication)"
        ) from error
    return _unpack_secrets(plaintext)


def _view_from_row(row: sqlite3.Row) -> JiraDataCenterCredentialView:
    has_secret = row["secret_ciphertext"] is not None
    return JiraDataCenterCredentialView(
        credential_type=row["credential_type"],  # type: ignore[arg-type]
        configured_instance_id=row["configured_instance_id"],
        connector_id=row["connector_id"],
        has_secret=has_secret,
        access_token_expires_at=_optional_float(row["access_token_expires_at"]),
        account_name=_optional_str(row["account_name"]),
        site=_site_from_row(row),
        project_keys=_parse_project_keys(row["project_keys_json"]),
        last_synced_at=_optional_str(row["last_synced_at"]),
        last_sync_new=_optional_int(row["last_sync_new"]),
        last_sync_updated=_optional_int(row["last_sync_updated"]),
        last_sync_unchanged=_optional_int(row["last_sync_unchanged"]),
        last_sync_removed=_optional_int(row["last_sync_removed"]),
        last_sync_failed=_optional_int(row["last_sync_failed"]),
        reauthorization_required=bool(row["reauthorization_required"]),
    )


def _credential_from_row(
    crypto: SecretCrypto,
    row: sqlite3.Row,
    *,
    workspace_id: str,
) -> JiraDataCenterCredential:
    secrets = _decrypt_secrets(crypto, row, workspace_id=workspace_id)
    return JiraDataCenterCredential(
        credential_type=row["credential_type"],  # type: ignore[arg-type]
        configured_instance_id=row["configured_instance_id"],
        connector_id=row["connector_id"],
        access_token=secrets.access_token,
        refresh_token=secrets.refresh_token,
        pat=secrets.pat,
        access_token_expires_at=_optional_float(row["access_token_expires_at"]),
        account_name=_optional_str(row["account_name"]),
        site=_site_from_row(row),
        project_keys=_parse_project_keys(row["project_keys_json"]),
        last_synced_at=_optional_str(row["last_synced_at"]),
        last_sync_new=_optional_int(row["last_sync_new"]),
        last_sync_updated=_optional_int(row["last_sync_updated"]),
        last_sync_unchanged=_optional_int(row["last_sync_unchanged"]),
        last_sync_removed=_optional_int(row["last_sync_removed"]),
        last_sync_failed=_optional_int(row["last_sync_failed"]),
        reauthorization_required=bool(row["reauthorization_required"]),
    )


def _upsert_credential(
    connection: sqlite3.Connection,
    crypto: SecretCrypto,
    workspace_id: str,
    value: JiraDataCenterCredential,
) -> None:
    envelope = _encrypt_secrets(crypto, value, workspace_id=workspace_id)
    site = value.site
    connection.execute(
        "INSERT INTO jira_dc_credentials ("
        "workspace_id, configured_instance_id, connector_id, credential_type, "
        "secret_ciphertext, secret_nonce, encryption_key_version, "
        "access_token_expires_at, account_name, site_instance_id, site_url, "
        "site_name, project_keys_json, last_synced_at, last_sync_new, "
        "last_sync_updated, last_sync_unchanged, last_sync_removed, "
        "last_sync_failed, reauthorization_required"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(workspace_id) DO UPDATE SET "
        "configured_instance_id = excluded.configured_instance_id, "
        "connector_id = excluded.connector_id, "
        "credential_type = excluded.credential_type, "
        "secret_ciphertext = excluded.secret_ciphertext, "
        "secret_nonce = excluded.secret_nonce, "
        "encryption_key_version = excluded.encryption_key_version, "
        "access_token_expires_at = excluded.access_token_expires_at, "
        "account_name = excluded.account_name, "
        "site_instance_id = excluded.site_instance_id, "
        "site_url = excluded.site_url, "
        "site_name = excluded.site_name, "
        "project_keys_json = excluded.project_keys_json, "
        "last_synced_at = excluded.last_synced_at, "
        "last_sync_new = excluded.last_sync_new, "
        "last_sync_updated = excluded.last_sync_updated, "
        "last_sync_unchanged = excluded.last_sync_unchanged, "
        "last_sync_removed = excluded.last_sync_removed, "
        "last_sync_failed = excluded.last_sync_failed, "
        "reauthorization_required = excluded.reauthorization_required",
        (
            workspace_id,
            value.configured_instance_id,
            value.connector_id,
            value.credential_type,
            None if envelope is None else envelope.ciphertext,
            None if envelope is None else envelope.nonce,
            None if envelope is None else envelope.key_version,
            value.access_token_expires_at,
            value.account_name,
            None if site is None else site.instance_id,
            None if site is None else site.site_url,
            None if site is None else site.name,
            json.dumps(list(value.project_keys)),
            value.last_synced_at,
            value.last_sync_new,
            value.last_sync_updated,
            value.last_sync_unchanged,
            value.last_sync_removed,
            value.last_sync_failed,
            int(value.reauthorization_required),
        ),
    )


def jira_dc_credential_exists(path: Path, workspace_id: str) -> bool:
    """Return whether a Hub DC credential row exists for ``workspace_id``.

    Presence is metadata only: no ciphertext is read, so the vault master key
    is not required. SQLite failures propagate so callers fail closed.
    """
    workspace = require_workspace_id(workspace_id)
    _ensure_migrations(path)
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT 1 FROM jira_dc_credentials WHERE workspace_id = ? LIMIT 1",
            (workspace,),
        ).fetchone()
    finally:
        connection.close()
    return row is not None


class SqlJiraDataCenterCredentialStore:
    """Catalog SQLite adapter for workspace-scoped Jira DC Hub credentials."""

    def __init__(self, path: Path, *, crypto: SecretCrypto | None) -> None:
        if crypto is None:
            raise RuntimeError(
                "credential vault master key is required for Jira Data Center Hub store"
            )
        self._path = path
        self._crypto = crypto
        _ensure_migrations(path)

    def load(self, workspace_id: str) -> JiraDataCenterCredentialView | None:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            row = connection.execute(
                "SELECT * FROM jira_dc_credentials WHERE workspace_id = ?",
                (workspace,),
            ).fetchone()
        return None if row is None else _view_from_row(row)

    def reveal(self, workspace_id: str) -> JiraDataCenterCredentialSecrets | None:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            row = connection.execute(
                "SELECT * FROM jira_dc_credentials WHERE workspace_id = ?",
                (workspace,),
            ).fetchone()
        if row is None:
            return None
        return _decrypt_secrets(self._crypto, row, workspace_id=workspace)

    def save(
        self, workspace_id: str, credential: JiraDataCenterCredential
    ) -> JiraDataCenterCredentialView:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as db:
            db.execute("BEGIN IMMEDIATE")
            _upsert_credential(db, self._crypto, workspace, credential)
            db.commit()
        loaded = self.load(workspace)
        if loaded is None:
            raise RuntimeError("Jira Data Center credential save did not persist")
        return loaded

    def clear(self, workspace_id: str) -> bool:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            cursor = connection.execute(
                "DELETE FROM jira_dc_credentials WHERE workspace_id = ?",
                (workspace,),
            )
            return cursor.rowcount > 0

    def clear_secrets(self, workspace_id: str) -> JiraDataCenterCredentialView | None:
        """Null the secret envelope and mark reauth without decrypting ciphertext.

        Matches the AI vault pattern of rotate/revoke without reading old secrets,
        so a changed master key or tampered ciphertext can still enter reconnect.
        """
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE jira_dc_credentials SET "
                "secret_ciphertext = NULL, secret_nonce = NULL, "
                "encryption_key_version = NULL, access_token_expires_at = NULL, "
                "reauthorization_required = 1 "
                "WHERE workspace_id = ?",
                (workspace,),
            )
            connection.commit()
            if cursor.rowcount == 0:
                return None
        return self.load(workspace)

    def mutate(self, workspace_id: str, mutator) -> JiraDataCenterCredentialView | None:
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM jira_dc_credentials WHERE workspace_id = ?",
                (workspace,),
            ).fetchone()
            current = (
                None
                if row is None
                else _credential_from_row(self._crypto, row, workspace_id=workspace)
            )
            next_value = mutator(current)
            if next_value is None:
                connection.commit()
                return None if current is None else current.public_view()
            if isinstance(next_value, ConnectionStoreDelete):
                connection.execute(
                    "DELETE FROM jira_dc_credentials WHERE workspace_id = ?",
                    (workspace,),
                )
                connection.commit()
                return None
            _upsert_credential(connection, self._crypto, workspace, next_value)
            connection.commit()
        return self.load(workspace)


def _verifier_aad(
    *,
    workspace_id: str,
    configured_instance_id: str,
    connector_id: str,
    encryption_key_version: int,
) -> SecretAad:
    return SecretAad(
        credential_id=f"oauth_state:{configured_instance_id}:{connector_id}",
        workspace_id=workspace_id,
        provider=_PROVIDER,
        schema_version=_AAD_SCHEMA_VERSION,
        encryption_key_version=encryption_key_version,
    )


class SqlJiraDataCenterOAuthStateStore:
    """Catalog SQLite adapter for hashed OAuth state + encrypted PKCE verifier."""

    def __init__(
        self,
        path: Path,
        *,
        ttl_seconds: int,
        crypto: SecretCrypto | None = None,
    ) -> None:
        if crypto is None:
            raise RuntimeError(
                "credential vault master key is required for Jira Data Center OAuth state"
            )
        self._path = path
        self._ttl_seconds = ttl_seconds
        self._crypto = crypto
        _ensure_migrations(path)

    def issue(
        self,
        *,
        user_id: str,
        workspace_id: str,
        configured_instance_id: str,
        connector_id: str,
        code_verifier: str,
    ) -> str:
        workspace = require_workspace_id(workspace_id)
        user = user_id.strip()
        instance = configured_instance_id.strip()
        connector = connector_id.strip()
        verifier = code_verifier.strip()
        if not user:
            raise ValueError("user_id must be non-empty")
        if not instance:
            raise ValueError("configured_instance_id must be non-empty")
        if not connector:
            raise ValueError("connector_id must be non-empty")
        if not verifier:
            raise ValueError("code_verifier must be non-empty")
        nonce = secrets.token_urlsafe(32)
        digest = _hash_nonce(nonce)
        aad = _verifier_aad(
            workspace_id=workspace,
            configured_instance_id=instance,
            connector_id=connector,
            encryption_key_version=self._crypto.key_version,
        )
        try:
            envelope = self._crypto.encrypt(verifier.encode("utf-8"), aad=aad)
        except SecretCryptoError as error:
            raise RuntimeError("Jira Data Center OAuth verifier encrypt failed") from error
        now = time.time()
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM jira_dc_oauth_states WHERE expires_at <= ?",
                (now,),
            )
            connection.execute(
                "INSERT INTO jira_dc_oauth_states ("
                "nonce_digest, user_id, workspace_id, configured_instance_id, "
                "connector_id, expires_at, verifier_ciphertext, verifier_nonce, "
                "encryption_key_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    digest,
                    user,
                    workspace,
                    instance,
                    connector,
                    now + self._ttl_seconds,
                    envelope.ciphertext,
                    envelope.nonce,
                    envelope.key_version,
                ),
            )
            connection.commit()
        return nonce

    def consume(
        self,
        nonce: str | None,
        *,
        user_id: str,
        workspace_id: str,
        configured_instance_id: str,
    ) -> JiraDataCenterOAuthConsumedTransaction | None:
        """Consume state; recover connector_id + verifier from the server row only."""
        if not nonce:
            return None
        workspace = require_workspace_id(workspace_id)
        user = user_id.strip()
        instance = configured_instance_id.strip()
        if not user or not instance:
            return None
        digest = _hash_nonce(nonce)
        now = time.time()
        with _connect(self._path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM jira_dc_oauth_states WHERE expires_at <= ?",
                (now,),
            )
            row = connection.execute(
                "SELECT * FROM jira_dc_oauth_states WHERE nonce_digest = ?",
                (digest,),
            ).fetchone()
            if row is None:
                connection.commit()
                return None
            if (
                row["user_id"] != user
                or row["workspace_id"] != workspace
                or row["configured_instance_id"] != instance
            ):
                connection.commit()
                return None
            ciphertext = row["verifier_ciphertext"]
            verifier_nonce = row["verifier_nonce"]
            key_version = row["encryption_key_version"]
            connector = str(row["connector_id"])
            if ciphertext is None or verifier_nonce is None or key_version is None:
                connection.execute(
                    "DELETE FROM jira_dc_oauth_states WHERE nonce_digest = ?",
                    (digest,),
                )
                connection.commit()
                return None
            aad = _verifier_aad(
                workspace_id=workspace,
                configured_instance_id=instance,
                connector_id=connector,
                encryption_key_version=int(key_version),
            )
            try:
                plaintext = self._crypto.decrypt(
                    SecretEnvelope(
                        ciphertext=bytes(ciphertext),
                        nonce=bytes(verifier_nonce),
                        key_version=int(key_version),
                    ),
                    aad=aad,
                )
                verifier = plaintext.decode("utf-8")
            except (SecretCryptoError, UnicodeDecodeError):
                connection.execute(
                    "DELETE FROM jira_dc_oauth_states WHERE nonce_digest = ?",
                    (digest,),
                )
                connection.commit()
                return None
            connection.execute(
                "DELETE FROM jira_dc_oauth_states WHERE nonce_digest = ?",
                (digest,),
            )
            connection.commit()
            return JiraDataCenterOAuthConsumedTransaction(
                user_id=user,
                workspace_id=workspace,
                configured_instance_id=instance,
                connector_id=connector,
                code_verifier=verifier,
            )

    def clear_for_connection(
        self,
        *,
        workspace_id: str,
        configured_instance_id: str,
        connector_id: str,
    ) -> int:
        """Delete outstanding OAuth state rows for a Hub connection (disconnect)."""
        workspace = require_workspace_id(workspace_id)
        with _connect(self._path) as connection:
            cursor = connection.execute(
                "DELETE FROM jira_dc_oauth_states WHERE workspace_id = ? "
                "AND configured_instance_id = ? AND connector_id = ?",
                (
                    workspace,
                    configured_instance_id.strip(),
                    connector_id.strip(),
                ),
            )
            return cursor.rowcount
