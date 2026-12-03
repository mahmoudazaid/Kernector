"""Wire admin user-lifecycle use cases (#454)."""

from __future__ import annotations

from dataclasses import dataclass

from application.auth.user_admin import (
    CreateUser,
    DisableUser,
    ListUsers,
    ReactivateUser,
    ResetUserPassword,
)
from application.errors import ConfigurationError
from composition.auth import build_auth_store
from infrastructure.config import Settings
from infrastructure.mcp_access.catalog_revoke import SqlMcpAccessCatalogStore


@dataclass(frozen=True, slots=True)
class UserAdminUseCases:
    create: CreateUser
    list: ListUsers
    disable: DisableUser
    reactivate: ReactivateUser
    reset_password: ResetUserPassword


def build_mcp_access_catalog_store(settings: Settings) -> SqlMcpAccessCatalogStore:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    return SqlMcpAccessCatalogStore(path)


def build_user_admin_use_cases(settings: Settings) -> UserAdminUseCases:
    auth = build_auth_store(settings)
    mcp = build_mcp_access_catalog_store(settings)
    return UserAdminUseCases(
        create=CreateUser(auth=auth, mcp=mcp),
        list=ListUsers(auth=auth),
        disable=DisableUser(auth=auth, mcp=mcp),
        reactivate=ReactivateUser(auth=auth, mcp=mcp),
        reset_password=ResetUserPassword(auth=auth, mcp=mcp),
    )
