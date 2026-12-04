"""Application use cases for local auth (#182, #454)."""

from application.auth.login import Login, LoginFailedError, LoginResult
from application.auth.preferences import (
    PreferenceView,
    catalog_allows_pair,
    project_preferences,
    require_catalog_pair,
)
from application.auth.user_admin import (
    CannotDisableSelfError,
    CreateUser,
    DisableUser,
    ListUsers,
    ReactivateUser,
    ResetUserPassword,
    UserAdminNotFoundError,
    UserSummary,
)

__all__ = [
    "CannotDisableSelfError",
    "CreateUser",
    "DisableUser",
    "ListUsers",
    "Login",
    "LoginFailedError",
    "LoginResult",
    "PreferenceView",
    "ReactivateUser",
    "ResetUserPassword",
    "UserAdminNotFoundError",
    "UserSummary",
    "catalog_allows_pair",
    "project_preferences",
    "require_catalog_pair",
]
