"""Shared password policy for create and admin credential reset (#454)."""

from __future__ import annotations

PASSWORD_MAX_LEN = 1024


class PasswordPolicyError(ValueError):
    """Raised when a password violates the shared policy."""


def validate_password(password: str) -> None:
    """Reject empty or oversized passwords.

    Confirmation matching is UI-only; FastAPI/CLI still call this policy.
    """
    if not password:
        raise PasswordPolicyError("password is required")
    if len(password) > PASSWORD_MAX_LEN:
        raise PasswordPolicyError(
            f"password must be at most {PASSWORD_MAX_LEN} characters"
        )
