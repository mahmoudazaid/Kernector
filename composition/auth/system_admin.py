"""System Admin bootstrap, grant, and revoke composition (#456)."""

from __future__ import annotations

from application.errors import ConfigurationError
from domain.auth.models import SystemRole
from domain.auth.ports import LocalAuthStore
from infrastructure.auth.errors import (
    AuthStoreError,
    DisabledUserError,
    LastSystemAdminError,
    UserNotFoundError,
)
from infrastructure.config import Settings


def _resolve_store(
    auth_store: LocalAuthStore | None,
    settings: Settings | None,
) -> LocalAuthStore:
    if auth_store is not None:
        return auth_store
    from composition.auth import build_auth_store

    return build_auth_store(settings)


def bootstrap_or_grant_system_admin(
    username: str,
    *,
    actor_username: str | None,
    auth_store: LocalAuthStore | None = None,
    settings: Settings | None = None,
) -> SystemRole:
    """Bootstrap the first System Admin, or grant another via an enabled actor.

    When enabled-admin count is zero, *actor_username* may be ``None`` (bootstrap
    / recovery). When any enabled admin exists, *actor_username* must name an
    enabled ``system_admin``. Disabled target users are rejected.
    """
    store = _resolve_store(auth_store, settings)
    user = store.get_user_by_username(username)
    if user is None:
        raise ConfigurationError(f"user {username!r} not found")
    if user.status != "active":
        raise ConfigurationError(f"user {username!r} is disabled")

    enabled = store.count_enabled_system_admins()
    if enabled == 0:
        try:
            return store.grant_system_admin(user.user_id)
        except DisabledUserError as error:
            raise ConfigurationError(str(error)) from error
        except AuthStoreError as error:
            raise ConfigurationError(str(error)) from error

    if actor_username is None:
        raise ConfigurationError(
            "an enabled System Admin already exists; pass --actor to grant another"
        )
    actor = store.get_user_by_username(actor_username)
    if actor is None or actor.status != "active":
        raise ConfigurationError(
            "actor must be an enabled System Admin"
        )
    actor_role = store.get_system_role(actor.user_id)
    if (
        actor_role is None
        or actor_role.role != "system_admin"
        or actor_role.status != "active"
    ):
        raise ConfigurationError(
            "actor must be an enabled System Admin"
        )
    try:
        return store.grant_system_admin(user.user_id)
    except DisabledUserError as error:
        raise ConfigurationError(str(error)) from error
    except AuthStoreError as error:
        raise ConfigurationError(str(error)) from error


def revoke_system_admin_for_username(
    username: str,
    *,
    auth_store: LocalAuthStore | None = None,
    settings: Settings | None = None,
) -> None:
    """Revoke System Admin for *username*; surface last-admin as ConfigurationError."""
    store = _resolve_store(auth_store, settings)
    user = store.get_user_by_username(username)
    if user is None:
        raise ConfigurationError(f"user {username!r} not found")
    try:
        store.revoke_system_admin(user.user_id)
    except LastSystemAdminError as error:
        raise ConfigurationError(str(error)) from error
    except UserNotFoundError as error:
        raise ConfigurationError(str(error)) from error
    except AuthStoreError as error:
        raise ConfigurationError(str(error)) from error
