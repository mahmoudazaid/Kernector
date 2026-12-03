"""Shared password policy for create and admin reset (#454)."""

from __future__ import annotations

import pytest

from domain.auth.password_policy import (
    PASSWORD_MAX_LEN,
    PasswordPolicyError,
    validate_password,
)


def test_validate_password_accepts_non_empty_within_max() -> None:
    validate_password("secret-password")


def test_validate_password_rejects_empty() -> None:
    with pytest.raises(PasswordPolicyError, match="required"):
        validate_password("")


def test_validate_password_rejects_over_max() -> None:
    with pytest.raises(PasswordPolicyError, match="at most"):
        validate_password("x" * (PASSWORD_MAX_LEN + 1))
