"""SQLite store for local users, sessions, preferences, membership, system roles."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from infrastructure.auth.sql_rbac_uow import SqlRbacUnitOfWork

from domain.auth.models import (
    MEMBER_ROLE,
    SYSTEM_ADMIN_ROLE,
    LoginAttemptState,
    ProjectGrant,
    StoredPreferences,
    StoredSession,
    StoredUser,
    SystemRole,
    WorkspaceMembership,
    WorkspaceRecord,
)
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME_ID
from domain.auth.password_policy import (
    PASSWORD_MAX_LEN,
    PasswordPolicyError,
    validate_password,
)
from domain.auth.passwords import hash_password, verify_password
from domain.auth.principal import Principal, new_user_id
from domain.auth.sessions import (
    generate_session_id,
    hash_session_id,
)
from domain.auth.workspace_lifecycle_audit import (
    WorkspaceLifecycleAuditEvent,
    new_workspace_lifecycle_event_id,
)
from domain.auth.workspace_validation import DuplicateWorkspaceError
from infrastructure.auth.errors import (
    AuthStoreError,
    DisabledUserError,
    DuplicateUsernameError,
    LastSystemAdminError,
    MembershipRequiredError,
    UsernamePolicyError,
    UserNotFoundError,
)
from infrastructure.catalog import _connection
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.catalog.workspace import require_workspace_id

_MIGRATIONS = Path(__file__).resolve().parent / "migrations"
_USERNAME_MAX_LEN = 64
_PASSWORD_MAX_LEN = PASSWORD_MAX_LEN
_ATTEMPT_RETENTION = timedelta(days=7)

# Fixed dummy hash so missing-user auth takes the same scrypt path as a hit.
_DUMMY_PASSWORD_HASH = hash_password("kernector-timing-dummy")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _parse_instant(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        return instant.replace(tzinfo=UTC)
    return instant


class SqlAuthStore:
    """Persist local auth users, sessions, preferences, and login attempts."""

    def __init__(self, path: Path) -> None:
        self._path = path
        try:
            apply_migrations(path, migrations_dir=_MIGRATIONS)
            self.ensure_workspace_directory_backfill()
        except CatalogError as error:
            raise AuthStoreError(
                f"could not apply auth migrations at {path}"
            ) from error

    def create_user(self, username: str, password: str) -> StoredUser:
        """Insert a new user with a hashed password."""
        username = username.strip()
        if not username:
            raise UsernamePolicyError("username is required")
        if len(username) > _USERNAME_MAX_LEN:
            raise UsernamePolicyError(
                f"username must be at most {_USERNAME_MAX_LEN} characters"
            )
        try:
            validate_password(password)
        except PasswordPolicyError as error:
            raise AuthStoreError(str(error)) from error
        user_id = new_user_id()
        now = _now()
        password_hash = hash_password(password)
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_users ("
                    "user_id, username, password_hash, created_at, updated_at, status"
                    ") VALUES (?, ?, ?, ?, ?, 'active')",
                    (user_id, username, password_hash, now, now),
                )
            except sqlite3.IntegrityError as error:
                raise DuplicateUsernameError(
                    f"username {username!r} already exists"
                ) from error
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not create user at {self._path}"
                ) from error
        return StoredUser(
            user_id=user_id,
            username=username,
            password_hash=password_hash,
            created_at=now,
            updated_at=now,
            status="active",
        )

    def get_user_by_username(self, username: str) -> StoredUser | None:
        """Return the user row for *username*, or ``None``."""
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT user_id, username, password_hash, created_at, updated_at, "
                    "status "
                    "FROM auth_users WHERE username = ?",
                    (username.strip(),),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read user at {self._path}"
                ) from error
        if row is None:
            return None
        return _user_from_row(row)

    def get_user(self, user_id: str) -> StoredUser | None:
        """Return the user row for *user_id*, or ``None``."""
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT user_id, username, password_hash, created_at, updated_at, "
                    "status "
                    "FROM auth_users WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read user at {self._path}"
                ) from error
        if row is None:
            return None
        return _user_from_row(row)

    def list_users(self) -> tuple[StoredUser, ...]:
        """Return all users ordered by username (case-insensitive)."""
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT user_id, username, password_hash, created_at, updated_at, "
                    "status "
                    "FROM auth_users ORDER BY lower(username) ASC"
                ).fetchall()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not list users at {self._path}"
                ) from error
        return tuple(_user_from_row(row) for row in rows)

    def authenticate(self, username: str, password: str) -> Principal | None:
        """Return a principal when credentials match, else ``None``."""
        user = self.get_user_by_username(username)
        if user is None:
            verify_password(password, _DUMMY_PASSWORD_HASH)
            return None
        if user.status != "active":
            verify_password(password, _DUMMY_PASSWORD_HASH)
            return None
        if not verify_password(password, user.password_hash):
            return None
        return Principal(user_id=user.user_id, username=user.username)

    def create_session(
        self,
        user_id: str,
        *,
        ttl_seconds: int,
        now: datetime | None = None,
    ) -> tuple[str, StoredSession]:
        """Issue a fresh session for *user_id*; return plaintext id and row."""
        if self.get_user(user_id) is None:
            raise UserNotFoundError(f"user_id {user_id!r} not found")
        clock = now or datetime.now(UTC)
        session_id = generate_session_id()
        session_hash = hash_session_id(session_id)
        created_at = clock.isoformat()
        expires_at = datetime.fromtimestamp(
            clock.timestamp() + ttl_seconds, tz=UTC
        ).isoformat()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_sessions ("
                    "session_id_hash, user_id, expires_at, revoked_at, created_at, "
                    "selected_workspace_id"
                    ") VALUES (?, ?, ?, NULL, ?, NULL)",
                    (session_hash, user_id, expires_at, created_at),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not create session at {self._path}"
                ) from error
        return session_id, StoredSession(
            session_id_hash=session_hash,
            user_id=user_id,
            expires_at=expires_at,
            created_at=created_at,
            revoked_at=None,
            selected_workspace_id=None,
        )

    def get_session(
        self,
        session_id: str,
        *,
        now: datetime | None = None,
    ) -> StoredSession | None:
        """Return an active (non-revoked, non-expired) session, or ``None``."""
        digest = hash_session_id(session_id)
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT session_id_hash, user_id, expires_at, revoked_at, created_at, "
                    "selected_workspace_id "
                    "FROM auth_sessions WHERE session_id_hash = ?",
                    (digest,),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read session at {self._path}"
                ) from error
        if row is None:
            return None
        session = _session_from_row(row)
        if session.revoked_at is not None:
            return None
        clock = now or datetime.now(UTC)
        if clock >= _parse_instant(session.expires_at):
            return None
        return session

    def set_session_selected_workspace(
        self, session_id: str, workspace_id: str | None
    ) -> bool:
        """Persist membership-validated workspace selection on the session."""
        digest = hash_session_id(session_id)
        with self._connect(write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE auth_sessions SET selected_workspace_id = ? "
                    "WHERE session_id_hash = ? AND revoked_at IS NULL",
                    (workspace_id, digest),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not update session workspace at {self._path}"
                ) from error
        return cursor.rowcount > 0

    def revoke_session(self, session_id: str, *, now: datetime | None = None) -> bool:
        """Mark a session revoked. Return whether a row was updated."""
        digest = hash_session_id(session_id)
        revoked_at = (now or datetime.now(UTC)).isoformat()
        with self._connect(write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE auth_sessions SET revoked_at = ? "
                    "WHERE session_id_hash = ? AND revoked_at IS NULL",
                    (revoked_at, digest),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not revoke session at {self._path}"
                ) from error
        return cursor.rowcount > 0

    def get_preferences(self, user_id: str) -> StoredPreferences | None:
        """Return stored preferences for *user_id*, or ``None`` if missing."""
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT user_id, provider, model, updated_at "
                    "FROM auth_user_preferences WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read preferences at {self._path}"
                ) from error
        if row is None:
            return None
        return StoredPreferences(
            user_id=row["user_id"],
            provider=row["provider"],
            model=row["model"],
            updated_at=row["updated_at"],
        )

    def put_preferences(
        self,
        user_id: str,
        *,
        provider: str | None,
        model: str | None,
    ) -> StoredPreferences:
        """Upsert preferred provider/model for *user_id*."""
        if self.get_user(user_id) is None:
            raise UserNotFoundError(f"user_id {user_id!r} not found")
        updated_at = _now()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_user_preferences ("
                    "user_id, provider, model, updated_at"
                    ") VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (user_id) DO UPDATE SET "
                    "provider = excluded.provider, "
                    "model = excluded.model, "
                    "updated_at = excluded.updated_at",
                    (user_id, provider, model, updated_at),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not write preferences at {self._path}"
                ) from error
        return StoredPreferences(
            user_id=user_id,
            provider=provider,
            model=model,
            updated_at=updated_at,
        )

    def get_login_attempts(self, username: str) -> LoginAttemptState | None:
        """Return login-attempt state for *username*, or ``None``."""
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT username, failure_count, locked_until, updated_at "
                    "FROM auth_login_attempts WHERE username = ?",
                    (username.strip(),),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read login attempts at {self._path}"
                ) from error
        if row is None:
            return None
        return LoginAttemptState(
            username=row["username"],
            failure_count=int(row["failure_count"]),
            locked_until=row["locked_until"],
            updated_at=row["updated_at"],
        )

    def claim_login_attempt(
        self,
        username: str,
        *,
        max_failures: int,
        lockout_seconds: int,
        now: datetime | None = None,
    ) -> LoginAttemptState | Literal["locked"]:
        """Atomically check lockout and increment failure_count before verify."""
        username = username.strip()
        if not username or len(username) > _USERNAME_MAX_LEN:
            # Reject oversized names without writing unbounded rows.
            return "locked"
        clock = now or datetime.now(UTC)
        updated_at = clock.isoformat()
        retention_cutoff = (clock - _ATTEMPT_RETENTION).isoformat()
        with self._connect(write=True) as connection:
            try:
                # Only prune rows that are not still locked (lockout may exceed 7d).
                connection.execute(
                    "DELETE FROM auth_login_attempts "
                    "WHERE updated_at < ? "
                    "AND (locked_until IS NULL OR locked_until < ?)",
                    (retention_cutoff, updated_at),
                )
                row = connection.execute(
                    "SELECT username, failure_count, locked_until, updated_at "
                    "FROM auth_login_attempts WHERE username = ?",
                    (username,),
                ).fetchone()
                failure_count = 1
                if row is not None:
                    locked_until_raw = row["locked_until"]
                    if locked_until_raw is not None:
                        locked_until_dt = _parse_instant(locked_until_raw)
                        if clock < locked_until_dt:
                            return "locked"
                        # Lockout expired — start a fresh window.
                        failure_count = 1
                    else:
                        failure_count = int(row["failure_count"]) + 1
                locked_until: str | None = None
                if failure_count >= max_failures:
                    locked_until = datetime.fromtimestamp(
                        clock.timestamp() + lockout_seconds, tz=UTC
                    ).isoformat()
                connection.execute(
                    "INSERT INTO auth_login_attempts ("
                    "username, failure_count, locked_until, updated_at"
                    ") VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (username) DO UPDATE SET "
                    "failure_count = excluded.failure_count, "
                    "locked_until = excluded.locked_until, "
                    "updated_at = excluded.updated_at",
                    (username, failure_count, locked_until, updated_at),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not write login attempts at {self._path}"
                ) from error
        return LoginAttemptState(
            username=username,
            failure_count=failure_count,
            locked_until=locked_until,
            updated_at=updated_at,
        )

    def record_login_failure(
        self,
        username: str,
        *,
        max_failures: int,
        lockout_seconds: int,
        now: datetime | None = None,
    ) -> LoginAttemptState:
        """Increment failure count (compat wrapper around claim_login_attempt)."""
        result = self.claim_login_attempt(
            username,
            max_failures=max_failures,
            lockout_seconds=lockout_seconds,
            now=now,
        )
        if result == "locked":
            state = self.get_login_attempts(username)
            if state is not None:
                return state
            clock = now or datetime.now(UTC)
            return LoginAttemptState(
                username=username.strip(),
                failure_count=max_failures,
                locked_until=datetime.fromtimestamp(
                    clock.timestamp() + lockout_seconds, tz=UTC
                ).isoformat(),
                updated_at=clock.isoformat(),
            )
        return result

    def clear_login_attempts(self, username: str) -> None:
        """Clear failure/lockout state after a successful login."""
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "DELETE FROM auth_login_attempts WHERE username = ?",
                    (username.strip(),),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not clear login attempts at {self._path}"
                ) from error

    def is_locked(
        self, username: str, *, now: datetime | None = None
    ) -> bool:
        """Return whether *username* is currently locked out."""
        state = self.get_login_attempts(username)
        if state is None or state.locked_until is None:
            return False
        clock = now or datetime.now(UTC)
        return clock < _parse_instant(state.locked_until)

    def grant_membership(
        self, principal_id: str, workspace_id: str, *, role: str = MEMBER_ROLE
    ) -> WorkspaceMembership:
        """Ensure an active membership. Default role remains ``member`` (#446)."""
        workspace_id = require_workspace_id(workspace_id)
        role = _normalize_workspace_role(role)
        if self.get_user(principal_id) is None:
            raise UserNotFoundError("user not found")
        now = _now()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_workspace_memberships ("
                    "principal_id, workspace_id, role, status, created_at, updated_at"
                    ") VALUES (?, ?, ?, 'active', ?, ?) "
                    "ON CONFLICT(principal_id, workspace_id) DO UPDATE SET "
                    "role = excluded.role, status = 'active', "
                    "updated_at = excluded.updated_at",
                    (principal_id, workspace_id, role, now, now),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO auth_workspace_active_schemes "
                    "(workspace_id, scheme_id) VALUES (?, ?)",
                    (workspace_id, DEFAULT_PERMISSION_SCHEME_ID),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO auth_workspaces ("
                    "workspace_id, name, lifecycle, created_at, updated_at"
                    ") VALUES (?, ?, 'active', ?, ?)",
                    (workspace_id, workspace_id, now, now),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not grant membership at {self._path}"
                ) from error
        membership = self.get_membership(principal_id, workspace_id)
        if membership is None:
            raise AuthStoreError(
                f"could not read membership after grant at {self._path}"
            )
        return membership

    def set_membership_role(
        self, principal_id: str, workspace_id: str, role: str
    ) -> WorkspaceMembership:
        """Update role on an existing membership row."""
        workspace_id = require_workspace_id(workspace_id)
        role = _normalize_workspace_role(role)
        now = _now()
        with self._connect(write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE auth_workspace_memberships "
                    "SET role = ?, updated_at = ? "
                    "WHERE principal_id = ? AND workspace_id = ?",
                    (role, now, principal_id, workspace_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not set membership role at {self._path}"
                ) from error
            if cursor.rowcount == 0:
                raise AuthStoreError("membership not found")
        membership = self.get_membership(principal_id, workspace_id)
        if membership is None:
            raise AuthStoreError(
                f"could not read membership after role update at {self._path}"
            )
        return membership

    def get_membership(
        self, principal_id: str, workspace_id: str
    ) -> WorkspaceMembership | None:
        """Return the membership row, or ``None`` when absent."""
        workspace_id = require_workspace_id(workspace_id)
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT principal_id, workspace_id, role, status "
                    "FROM auth_workspace_memberships "
                    "WHERE principal_id = ? AND workspace_id = ?",
                    (principal_id, workspace_id),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read membership at {self._path}"
                ) from error
        if row is None:
            return None
        return _membership_from_row(row)

    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
        """Return every membership for *principal_id*."""
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT principal_id, workspace_id, role, status "
                    "FROM auth_workspace_memberships "
                    "WHERE principal_id = ? "
                    "ORDER BY workspace_id COLLATE BINARY",
                    (principal_id,),
                ).fetchall()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not list memberships at {self._path}"
                ) from error
        return tuple(_membership_from_row(row) for row in rows)

    def list_membership_workspace_ids(self) -> frozenset[str]:
        """Return distinct workspace ids that appear in membership rows."""
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT DISTINCT workspace_id FROM auth_workspace_memberships "
                    "ORDER BY workspace_id COLLATE BINARY"
                ).fetchall()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not list membership workspace ids at {self._path}"
                ) from error
        return frozenset(
            str(row[0]).strip()
            for row in rows
            if isinstance(row[0], str) and str(row[0]).strip()
        )

    def list_workspaces(self) -> tuple[WorkspaceRecord, ...]:
        """Return every workspace directory row (#457)."""
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT workspace_id, name, lifecycle, created_by_user_id "
                    "FROM auth_workspaces "
                    "ORDER BY workspace_id COLLATE BINARY"
                ).fetchall()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not list workspaces at {self._path}"
                ) from error
        return tuple(_workspace_from_row(row) for row in rows)

    def get_workspace(self, workspace_id: str) -> WorkspaceRecord | None:
        """Return one workspace directory row, or ``None`` when absent."""
        workspace_id = require_workspace_id(workspace_id)
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT workspace_id, name, lifecycle, created_by_user_id "
                    "FROM auth_workspaces WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read workspace at {self._path}"
                ) from error
        if row is None:
            return None
        return _workspace_from_row(row)

    def create_workspace(
        self,
        workspace_id: str,
        name: str,
        *,
        created_by_user_id: str,
    ) -> WorkspaceRecord:
        """Insert workspace, default scheme, and succeeded lifecycle audit (#583).

        Does not grant membership. Duplicate ``workspace_id`` raises
        ``DuplicateWorkspaceError`` without writing a second audit row.
        """
        workspace_id = require_workspace_id(workspace_id)
        cleaned_name = name.strip()
        if not cleaned_name:
            raise AuthStoreError("name is required")
        if not created_by_user_id.strip():
            raise AuthStoreError("created_by_user_id is required")
        now = _now()
        event_id = new_workspace_lifecycle_event_id()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_workspaces ("
                    "workspace_id, name, lifecycle, created_at, updated_at, "
                    "created_by_user_id"
                    ") VALUES (?, ?, 'active', ?, ?, ?)",
                    (
                        workspace_id,
                        cleaned_name,
                        now,
                        now,
                        created_by_user_id,
                    ),
                )
                connection.execute(
                    "INSERT INTO auth_workspace_active_schemes ("
                    "workspace_id, scheme_id"
                    ") VALUES (?, ?)",
                    (workspace_id, DEFAULT_PERMISSION_SCHEME_ID),
                )
                connection.execute(
                    "INSERT INTO auth_workspace_lifecycle_audit ("
                    "event_id, occurred_at, actor_user_id, action, "
                    "workspace_id, outcome, detail_code"
                    ") VALUES (?, ?, ?, 'workspace.create', ?, 'succeeded', NULL)",
                    (event_id, now, created_by_user_id, workspace_id),
                )
            except sqlite3.IntegrityError as error:
                raise DuplicateWorkspaceError(
                    f"workspace {workspace_id!r} already exists"
                ) from error
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not create workspace at {self._path}"
                ) from error
        return WorkspaceRecord(
            workspace_id=workspace_id,
            name=cleaned_name,
            lifecycle="active",
            created_by_user_id=created_by_user_id,
        )

    def append_workspace_lifecycle_audit(
        self, event: WorkspaceLifecycleAuditEvent
    ) -> None:
        """Append one lifecycle audit row (#583)."""
        event_id = event.event_id.strip()
        if not event_id:
            raise AuthStoreError("event_id is required")
        actor = event.actor_user_id.strip()
        if not actor:
            raise AuthStoreError("actor_user_id is required")
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_workspace_lifecycle_audit ("
                    "event_id, occurred_at, actor_user_id, action, "
                    "workspace_id, outcome, detail_code"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        event_id,
                        event.occurred_at,
                        actor,
                        event.action,
                        event.workspace_id,
                        event.outcome,
                        event.detail_code,
                    ),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not append workspace lifecycle audit at {self._path}"
                ) from error

    def ensure_workspace_directory_backfill(self) -> None:
        """Insert-only backfill from memberships ∪ active schemes (#457).

        Existing ``name`` / ``lifecycle`` values are never updated.
        """
        now = _now()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT OR IGNORE INTO auth_workspaces ("
                    "workspace_id, name, lifecycle, created_at, updated_at"
                    ") "
                    "SELECT workspace_id, workspace_id, 'active', ?, ? FROM ("
                    "SELECT workspace_id FROM auth_workspace_memberships "
                    "UNION "
                    "SELECT workspace_id FROM auth_workspace_active_schemes"
                    ")",
                    (now, now),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not backfill workspaces at {self._path}"
                ) from error

    def disable_membership(self, principal_id: str, workspace_id: str) -> bool:
        """Mark membership disabled. Return whether a row was updated."""
        return self._set_membership_status(principal_id, workspace_id, "disabled")

    def revoke_membership(self, principal_id: str, workspace_id: str) -> bool:
        """Mark membership revoked. Return whether a row was updated."""
        return self._set_membership_status(principal_id, workspace_id, "revoked")

    def grant_membership_with_projects(
        self,
        principal_id: str,
        workspace_id: str,
        project_ids: tuple[str, ...],
        *,
        role: str = MEMBER_ROLE,
    ) -> tuple[WorkspaceMembership, tuple[ProjectGrant, ...]]:
        """Atomically ensure active membership and active grants for *project_ids*.

        Callers must validate that every project exists in the bound workspace
        before invoking this method. Raises ``UserNotFoundError`` when the
        principal is missing.
        """
        workspace_id = require_workspace_id(workspace_id)
        role = _normalize_workspace_role(role)
        if self.get_user(principal_id) is None:
            raise UserNotFoundError("user not found")
        cleaned: list[str] = []
        for project_id in project_ids:
            value = project_id.strip()
            if not value:
                raise AuthStoreError("project_id is required")
            cleaned.append(value)
        if not cleaned:
            raise AuthStoreError("project_id is required")
        now = _now()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_workspace_memberships ("
                    "principal_id, workspace_id, role, status, created_at, updated_at"
                    ") VALUES (?, ?, ?, 'active', ?, ?) "
                    "ON CONFLICT(principal_id, workspace_id) DO UPDATE SET "
                    "role = excluded.role, status = 'active', "
                    "updated_at = excluded.updated_at",
                    (principal_id, workspace_id, role, now, now),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO auth_workspace_active_schemes "
                    "(workspace_id, scheme_id) VALUES (?, ?)",
                    (workspace_id, DEFAULT_PERMISSION_SCHEME_ID),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO auth_workspaces ("
                    "workspace_id, name, lifecycle, created_at, updated_at"
                    ") VALUES (?, ?, 'active', ?, ?)",
                    (workspace_id, workspace_id, now, now),
                )
                for project_id in cleaned:
                    connection.execute(
                        "INSERT INTO auth_project_grants ("
                        "principal_id, workspace_id, project_id, status, "
                        "created_at, updated_at"
                        ") VALUES (?, ?, ?, 'active', ?, ?) "
                        "ON CONFLICT(principal_id, workspace_id, project_id) "
                        "DO UPDATE SET status = 'active', "
                        "updated_at = excluded.updated_at",
                        (principal_id, workspace_id, project_id, now, now),
                    )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not grant workspace access at {self._path}"
                ) from error
        membership = self.get_membership(principal_id, workspace_id)
        if membership is None:
            raise AuthStoreError(
                f"could not read membership after grant at {self._path}"
            )
        grants = tuple(
            grant
            for grant in self.list_project_grants(principal_id, workspace_id)
            if grant.project_id in cleaned and grant.status == "active"
        )
        return membership, grants

    def grant_project(
        self, principal_id: str, workspace_id: str, project_id: str
    ) -> ProjectGrant:
        """Ensure an active project grant under an active membership."""
        workspace_id = require_workspace_id(workspace_id)
        project_id = project_id.strip()
        if not project_id:
            raise AuthStoreError("project_id is required")
        membership = self.get_membership(principal_id, workspace_id)
        if membership is None or membership.status != "active":
            raise MembershipRequiredError("active membership required")
        now = _now()
        with self._connect(write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO auth_project_grants ("
                    "principal_id, workspace_id, project_id, status, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, 'active', ?, ?) "
                    "ON CONFLICT(principal_id, workspace_id, project_id) DO UPDATE SET "
                    "status = 'active', updated_at = excluded.updated_at",
                    (principal_id, workspace_id, project_id, now, now),
                )
            except sqlite3.IntegrityError as error:
                raise MembershipRequiredError(
                    "active membership required"
                ) from error
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not grant project at {self._path}"
                ) from error
        grants = self.list_project_grants(principal_id, workspace_id)
        for grant in grants:
            if grant.project_id == project_id:
                return grant
        raise AuthStoreError(
            f"could not read project grant after write at {self._path}"
        )

    def list_project_grants(
        self, principal_id: str, workspace_id: str
    ) -> tuple[ProjectGrant, ...]:
        """Return project grants for one principal in one workspace."""
        workspace_id = require_workspace_id(workspace_id)
        with self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT principal_id, workspace_id, project_id, status "
                    "FROM auth_project_grants "
                    "WHERE principal_id = ? AND workspace_id = ? "
                    "ORDER BY project_id COLLATE BINARY",
                    (principal_id, workspace_id),
                ).fetchall()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not list project grants at {self._path}"
                ) from error
        return tuple(_project_grant_from_row(row) for row in rows)

    def revoke_project_grant(
        self, principal_id: str, workspace_id: str, project_id: str
    ) -> bool:
        """Mark the grant revoked. Return whether a row was updated."""
        workspace_id = require_workspace_id(workspace_id)
        now = _now()
        with self._connect(write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE auth_project_grants "
                    "SET status = 'revoked', updated_at = ? "
                    "WHERE principal_id = ? AND workspace_id = ? AND project_id = ?",
                    (now, principal_id, workspace_id, project_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not revoke project grant at {self._path}"
                ) from error
            return cursor.rowcount > 0

    def _set_membership_status(
        self, principal_id: str, workspace_id: str, status: str
    ) -> bool:
        workspace_id = require_workspace_id(workspace_id)
        now = _now()
        with self._connect(write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE auth_workspace_memberships "
                    "SET status = ?, updated_at = ? "
                    "WHERE principal_id = ? AND workspace_id = ?",
                    (status, now, principal_id, workspace_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not update membership at {self._path}"
                ) from error
            return cursor.rowcount > 0

    def grant_system_admin(self, user_id: str) -> SystemRole:
        """Ensure an active ``system_admin`` row for *user_id*."""
        now = _now()
        with self._connect(write=True) as connection:
            user = _fetch_user(connection, user_id)
            if user is None:
                raise UserNotFoundError(f"user_id {user_id!r} not found")
            if user.status != "active":
                raise DisabledUserError(f"user_id {user_id!r} is disabled")
            try:
                connection.execute(
                    "INSERT INTO auth_system_roles ("
                    "user_id, role, status, granted_at"
                    ") VALUES (?, ?, 'active', ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET "
                    "role = excluded.role, status = 'active', "
                    "granted_at = excluded.granted_at",
                    (user_id, SYSTEM_ADMIN_ROLE, now),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not grant system admin at {self._path}"
                ) from error
            row = connection.execute(
                "SELECT user_id, role, status, granted_at "
                "FROM auth_system_roles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        assert row is not None
        return _system_role_from_row(row)

    def get_system_role(self, user_id: str) -> SystemRole | None:
        """Return the system role row for *user_id*, or ``None``."""
        with self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT user_id, role, status, granted_at "
                    "FROM auth_system_roles WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not read system role at {self._path}"
                ) from error
        if row is None:
            return None
        return _system_role_from_row(row)

    def list_system_roles(self, user_id: str) -> tuple[SystemRole, ...]:
        """Return system roles for *user_id* (at most one today)."""
        role = self.get_system_role(user_id)
        return () if role is None else (role,)

    def count_enabled_system_admins(self) -> int:
        """Count active system_admin rows whose user account is active."""
        with self._connect() as connection:
            return _count_enabled_system_admins(connection)

    def revoke_system_admin(self, user_id: str) -> bool:
        """Delete the system role row; fail if last enabled admin."""
        with self._connect(write=True) as connection:
            role = _fetch_system_role(connection, user_id)
            if role is None:
                return False
            if role.status == "active":
                _reject_if_last_enabled_admin(connection, user_id)
            try:
                cursor = connection.execute(
                    "DELETE FROM auth_system_roles WHERE user_id = ?",
                    (user_id,),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not revoke system admin at {self._path}"
                ) from error
            return cursor.rowcount > 0

    def disable_system_admin(self, user_id: str) -> bool:
        """Mark the system role disabled; fail if last enabled admin."""
        with self._connect(write=True) as connection:
            role = _fetch_system_role(connection, user_id)
            if role is None:
                return False
            if role.status == "active":
                _reject_if_last_enabled_admin(connection, user_id)
            try:
                cursor = connection.execute(
                    "UPDATE auth_system_roles SET status = 'disabled' "
                    "WHERE user_id = ?",
                    (user_id,),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not disable system admin at {self._path}"
                ) from error
            return cursor.rowcount > 0

    def disable_user(self, user_id: str) -> bool:
        """Mark the user disabled; fail if last enabled system admin."""
        now = _now()
        with self._connect(write=True) as connection:
            user = _fetch_user(connection, user_id)
            if user is None:
                return False
            if user.status == "disabled":
                return True
            role = _fetch_system_role(connection, user_id)
            if role is not None and role.status == "active":
                _reject_if_last_enabled_admin(connection, user_id)
            try:
                cursor = connection.execute(
                    "UPDATE auth_users SET status = 'disabled', updated_at = ? "
                    "WHERE user_id = ?",
                    (now, user_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not disable user at {self._path}"
                ) from error
            return cursor.rowcount > 0

    def disable_user_and_revoke_sessions(self, user_id: str) -> bool:
        """Disable user and revoke all sessions in one transaction (#454)."""
        now = _now()
        with self._connect(write=True) as connection:
            user = _fetch_user(connection, user_id)
            if user is None:
                return False
            if user.status != "disabled":
                role = _fetch_system_role(connection, user_id)
                if role is not None and role.status == "active":
                    _reject_if_last_enabled_admin(connection, user_id)
                try:
                    connection.execute(
                        "UPDATE auth_users SET status = 'disabled', updated_at = ? "
                        "WHERE user_id = ?",
                        (now, user_id),
                    )
                except sqlite3.Error as error:
                    raise AuthStoreError(
                        f"could not disable user at {self._path}"
                    ) from error
            try:
                connection.execute(
                    "UPDATE auth_sessions SET revoked_at = ? "
                    "WHERE user_id = ? AND revoked_at IS NULL",
                    (now, user_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not revoke sessions at {self._path}"
                ) from error
            return True

    def enable_user(self, user_id: str) -> bool:
        """Reactivate a disabled user without restoring sessions (#454)."""
        now = _now()
        with self._connect(write=True) as connection:
            user = _fetch_user(connection, user_id)
            if user is None:
                return False
            if user.status == "active":
                return True
            try:
                cursor = connection.execute(
                    "UPDATE auth_users SET status = 'active', updated_at = ? "
                    "WHERE user_id = ?",
                    (now, user_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not enable user at {self._path}"
                ) from error
            return cursor.rowcount > 0

    def set_password_and_revoke_sessions(self, user_id: str, password: str) -> bool:
        """Update password hash and revoke sessions atomically (#454)."""
        try:
            validate_password(password)
        except PasswordPolicyError as error:
            raise AuthStoreError(str(error)) from error
        now = _now()
        password_hash = hash_password(password)
        with self._connect(write=True) as connection:
            user = _fetch_user(connection, user_id)
            if user is None:
                raise UserNotFoundError(f"unknown user_id {user_id!r}")
            try:
                connection.execute(
                    "UPDATE auth_users SET password_hash = ?, updated_at = ? "
                    "WHERE user_id = ?",
                    (password_hash, now, user_id),
                )
                connection.execute(
                    "UPDATE auth_sessions SET revoked_at = ? "
                    "WHERE user_id = ? AND revoked_at IS NULL",
                    (now, user_id),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not set password and revoke sessions at {self._path}"
                ) from error
            return True

    def delete_user(self, user_id: str) -> bool:
        """Delete the user and related rows; fail if last enabled admin."""
        with self._connect(write=True) as connection:
            user = _fetch_user(connection, user_id)
            if user is None:
                return False
            role = _fetch_system_role(connection, user_id)
            if (
                role is not None
                and role.status == "active"
                and user.status == "active"
            ):
                _reject_if_last_enabled_admin(connection, user_id)
            try:
                connection.execute(
                    "DELETE FROM auth_system_roles WHERE user_id = ?",
                    (user_id,),
                )
                connection.execute(
                    "DELETE FROM auth_permission_grants WHERE principal_id = ?",
                    (user_id,),
                )
                connection.execute(
                    "DELETE FROM auth_project_grants WHERE principal_id = ?",
                    (user_id,),
                )
                connection.execute(
                    "DELETE FROM auth_workspace_memberships WHERE principal_id = ?",
                    (user_id,),
                )
                connection.execute(
                    "DELETE FROM auth_user_preferences WHERE user_id = ?",
                    (user_id,),
                )
                connection.execute(
                    "DELETE FROM auth_sessions WHERE user_id = ?",
                    (user_id,),
                )
                cursor = connection.execute(
                    "DELETE FROM auth_users WHERE user_id = ?",
                    (user_id,),
                )
            except sqlite3.Error as error:
                raise AuthStoreError(
                    f"could not delete user at {self._path}"
                ) from error
            return cursor.rowcount > 0

    @contextmanager
    def rbac_unit_of_work(self) -> Iterator[SqlRbacUnitOfWork]:
        """Open a ``BEGIN IMMEDIATE`` transaction for RBAC authorize-and-mutate."""
        from infrastructure.auth.sql_rbac_uow import SqlRbacUnitOfWork

        with self._connect(write=True) as connection:
            yield SqlRbacUnitOfWork(connection)

    @contextmanager
    def rbac_read_session(self) -> Iterator[SqlRbacUnitOfWork]:
        """Open a read connection for RBAC assignment/effective-permission loads.

        Does not take the SQLite write lock (no ``BEGIN IMMEDIATE``).
        """
        from infrastructure.auth.sql_rbac_uow import SqlRbacUnitOfWork

        with self._connect(write=False) as connection:
            yield SqlRbacUnitOfWork(connection)

    @contextmanager
    def _connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        try:
            connection = _connection.connect(self._path)
            connection.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as error:
            raise AuthStoreError(
                f"could not open auth store at {self._path}"
            ) from error
        try:
            if write:
                try:
                    connection.execute("BEGIN IMMEDIATE")
                except sqlite3.Error as error:
                    raise AuthStoreError(
                        f"could not begin auth transaction at {self._path}"
                    ) from error
            yield connection
            if write:
                try:
                    connection.commit()
                except sqlite3.Error as error:
                    raise AuthStoreError(
                        f"could not commit auth transaction at {self._path}"
                    ) from error
        except AuthStoreError:
            if write:
                connection.rollback()
            raise
        except Exception:
            if write:
                connection.rollback()
            raise
        finally:
            connection.close()


def _count_enabled_system_admins(connection: sqlite3.Connection) -> int:
    try:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM auth_system_roles r "
            "JOIN auth_users u ON u.user_id = r.user_id "
            "WHERE r.role = ? AND r.status = 'active' AND u.status = 'active'",
            (SYSTEM_ADMIN_ROLE,),
        ).fetchone()
    except sqlite3.Error as error:
        raise AuthStoreError("could not count enabled system admins") from error
    return int(row["n"] if row is not None else 0)


def _reject_if_last_enabled_admin(
    connection: sqlite3.Connection, user_id: str
) -> None:
    """Raise when *user_id* is the sole enabled system admin (same txn)."""
    enabled = _count_enabled_system_admins(connection)
    if enabled <= 1:
        role = _fetch_system_role(connection, user_id)
        user = _fetch_user(connection, user_id)
        if (
            role is not None
            and role.status == "active"
            and user is not None
            and user.status == "active"
        ):
            raise LastSystemAdminError(
                "cannot remove or disable the final enabled System Admin"
            )


def _fetch_user(
    connection: sqlite3.Connection, user_id: str
) -> StoredUser | None:
    try:
        row = connection.execute(
            "SELECT user_id, username, password_hash, created_at, updated_at, "
            "status "
            "FROM auth_users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    except sqlite3.Error as error:
        raise AuthStoreError("could not read user") from error
    if row is None:
        return None
    return _user_from_row(row)


def _fetch_system_role(
    connection: sqlite3.Connection, user_id: str
) -> SystemRole | None:
    try:
        row = connection.execute(
            "SELECT user_id, role, status, granted_at "
            "FROM auth_system_roles WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    except sqlite3.Error as error:
        raise AuthStoreError("could not read system role") from error
    if row is None:
        return None
    return _system_role_from_row(row)


def _user_from_row(row: sqlite3.Row) -> StoredUser:
    keys = set(row.keys())
    status = row["status"] if "status" in keys else "active"
    return StoredUser(
        user_id=row["user_id"],
        username=row["username"],
        password_hash=row["password_hash"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        status=status,
    )


def _system_role_from_row(row: sqlite3.Row) -> SystemRole:
    return SystemRole(
        user_id=row["user_id"],
        role=row["role"],
        status=row["status"],
        granted_at=row["granted_at"],
    )


_WORKSPACE_ROLES = frozenset({"workspace_admin", "member", "viewer"})


def _normalize_workspace_role(role: str) -> str:
    if role not in _WORKSPACE_ROLES:
        raise AuthStoreError(
            f"invalid workspace role {role!r}; "
            "expected workspace_admin, member, or viewer"
        )
    return role


def _session_from_row(row: sqlite3.Row) -> StoredSession:
    keys = set(row.keys())
    selected = (
        row["selected_workspace_id"] if "selected_workspace_id" in keys else None
    )
    return StoredSession(
        session_id_hash=row["session_id_hash"],
        user_id=row["user_id"],
        expires_at=row["expires_at"],
        created_at=row["created_at"],
        revoked_at=row["revoked_at"],
        selected_workspace_id=selected,
    )


def _workspace_from_row(row: sqlite3.Row) -> WorkspaceRecord:
    created_by = row["created_by_user_id"]
    return WorkspaceRecord(
        workspace_id=row["workspace_id"],
        name=row["name"],
        lifecycle=row["lifecycle"],
        created_by_user_id=(
            None if created_by is None else str(created_by).strip() or None
        ),
    )


def _membership_from_row(row: sqlite3.Row) -> WorkspaceMembership:
    return WorkspaceMembership(
        principal_id=row["principal_id"],
        workspace_id=row["workspace_id"],
        role=row["role"],
        status=row["status"],
    )


def _project_grant_from_row(row: sqlite3.Row) -> ProjectGrant:
    return ProjectGrant(
        principal_id=row["principal_id"],
        workspace_id=row["workspace_id"],
        project_id=row["project_id"],
        status=row["status"],
    )
