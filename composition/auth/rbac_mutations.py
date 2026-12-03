"""Wire RbacMutations to SqlAuthStore (#538)."""

from __future__ import annotations

from application.auth.rbac_mutations import RbacMutations
from composition.auth.authorization import build_authorization_policy
from domain.auth.ports import LocalAuthStore


def build_rbac_mutations(store: LocalAuthStore) -> RbacMutations:
    """Return application RBAC use cases bound to *store*."""
    return RbacMutations(
        open_uow=store.rbac_unit_of_work,  # type: ignore[attr-defined]
        open_read_uow=store.rbac_read_session,  # type: ignore[attr-defined]
        policy=build_authorization_policy(),
    )
