"""Wire admin user-lifecycle use cases (#454)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from application.auth.user_admin import (
    CreateUser,
    DisableUser,
    LastSystemAdminProtectedError,
    ListUsers,
    ReactivateUser,
    ResetUserPassword,
    UsernameTakenError,
)
from application.errors import ConfigurationError, InputRejectedError
from composition.auth import build_auth_store
from infrastructure.auth.errors import (
    DuplicateUsernameError,
    LastSystemAdminError,
    UsernamePolicyError,
)
from infrastructure.config import Settings
from infrastructure.mcp_access.catalog_revoke import SqlMcpAccessCatalogStore


@dataclass(frozen=True, slots=True)
class UserAdminUseCases:
    create: CreateUser
    list: ListUsers
    disable: DisableUser
    reactivate: ReactivateUser
    reset_password: ResetUserPassword


class _TranslatingUserAdminAuthStore:
    """Map infrastructure auth errors to application types for presentation."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def create_user(self, username: str, password: str):
        try:
            return self._inner.create_user(username, password)
        except UsernamePolicyError as error:
            raise InputRejectedError(str(error)) from error
        except DuplicateUsernameError as error:
            raise UsernameTakenError("username taken") from error

    def get_user(self, user_id: str):
        return self._inner.get_user(user_id)

    def list_users(self):
        return self._inner.list_users()

    def disable_user_and_revoke_sessions(self, user_id: str) -> bool:
        try:
            return self._inner.disable_user_and_revoke_sessions(user_id)
        except LastSystemAdminError as error:
            raise LastSystemAdminProtectedError("last system admin") from error

    def enable_user(self, user_id: str) -> bool:
        return self._inner.enable_user(user_id)

    def set_password_and_revoke_sessions(self, user_id: str, password: str) -> bool:
        return self._inner.set_password_and_revoke_sessions(user_id, password)


def build_mcp_access_catalog_store(settings: Settings) -> SqlMcpAccessCatalogStore:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    return SqlMcpAccessCatalogStore(path)


def build_user_admin_use_cases(settings: Settings) -> UserAdminUseCases:
    auth = _TranslatingUserAdminAuthStore(build_auth_store(settings))
    mcp = build_mcp_access_catalog_store(settings)
    return UserAdminUseCases(
        create=CreateUser(auth=auth, mcp=mcp),
        list=ListUsers(auth=auth),
        disable=DisableUser(auth=auth, mcp=mcp),
        reactivate=ReactivateUser(auth=auth, mcp=mcp),
        reset_password=ResetUserPassword(auth=auth, mcp=mcp),
    )
