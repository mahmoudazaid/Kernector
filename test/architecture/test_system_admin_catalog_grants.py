"""Architecture guard: System Admin grants stay catalog-derived (#509)."""

from __future__ import annotations

from domain.auth.permissions import (
    PERMISSION_CATALOG,
    ROLE_PERMISSIONS,
    SYSTEM_ADMIN_PERMISSIONS,
)


def test_system_admin_role_permissions_are_the_permission_catalog() -> None:
    """Prevent reintroducing a divergent explicit System Admin grant list."""
    assert SYSTEM_ADMIN_PERMISSIONS is PERMISSION_CATALOG
    assert ROLE_PERMISSIONS["system_admin"] is PERMISSION_CATALOG
    assert set(ROLE_PERMISSIONS) == {"system_admin"}
