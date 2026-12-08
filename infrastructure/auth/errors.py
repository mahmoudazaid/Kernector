"""Errors for the local auth SQLite store (#182)."""


class AuthStoreError(RuntimeError):
    """SQLite access to auth tables failed."""


class DuplicateUsernameError(AuthStoreError):
    """A user with the same username already exists."""


class DuplicateWorkspaceError(AuthStoreError):
    """A workspace with the same id already exists (#583)."""


class UsernamePolicyError(AuthStoreError):
    """Username failed local auth store rules (blank or too long)."""


class UserNotFoundError(AuthStoreError):
    """No user matched the lookup."""


class MembershipRequiredError(AuthStoreError):
    """Project grant requires an active workspace membership."""


class LastSystemAdminError(AuthStoreError):
    """Operation would leave zero enabled System Admins (#456)."""


class DisabledUserError(AuthStoreError):
    """Target user account is disabled (#456)."""
