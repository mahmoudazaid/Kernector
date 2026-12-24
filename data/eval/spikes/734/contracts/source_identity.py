"""Canonical Jira catalog identity mapping for #734 citation indexes.

Reuses ``project_source_id_prefix`` from the Jira connector so ShopNova and
private Jira corpora share one catalog form: ``{instance}/{project}:{key}``.
"""

from __future__ import annotations

from dataclasses import dataclass

from infrastructure.connectors.jira.issue_documents import project_source_id_prefix


class IdentityResolutionError(ValueError):
    """Raised for unknown, ambiguous, or cross-workspace identifiers."""


# Source-type → impact kinds the artifact can structurally support.
# Empty set = fail-closed (unknown type supports nothing).
_SOURCE_TYPE_KINDS: dict[str, frozenset[str]] = {
    "user_story": frozenset(
        {"requirement", "work_item", "conflict", "regression_risk"}
    ),
    "technical_story": frozenset(
        {"requirement", "work_item", "conflict", "regression_risk"}
    ),
    "epic": frozenset({"requirement", "work_item", "conflict", "regression_risk"}),
    "bug": frozenset({"work_item", "conflict", "regression_risk"}),
    "task": frozenset({"work_item", "conflict", "regression_risk"}),
    "sub_task": frozenset({"work_item", "conflict", "regression_risk"}),
    "test": frozenset({"test", "regression_risk"}),
    "test_plan": frozenset({"test", "regression_risk"}),
    "test_execution": frozenset({"test", "regression_risk"}),
}


def impact_kinds_for_source_type(source_type: str | None) -> frozenset[str]:
    """Return impact kinds an evidence artifact of this type may support."""
    if not source_type:
        return frozenset()
    return _SOURCE_TYPE_KINDS.get(str(source_type).strip().lower(), frozenset())


@dataclass(frozen=True)
class JiraCatalogIdentityMap:
    """Bidirectional external ↔ catalog ID map with collision checks."""

    instance_id: str
    project_key: str
    prefix: str
    external_to_catalog: dict[str, str]
    catalog_to_external: dict[str, str]

    @classmethod
    def build(
        cls,
        *,
        instance_id: str,
        project_key: str,
        external_ids: tuple[str, ...] | list[str],
    ) -> JiraCatalogIdentityMap:
        prefix = project_source_id_prefix(instance_id, project_key)
        external_to_catalog: dict[str, str] = {}
        catalog_to_external: dict[str, str] = {}
        for raw in external_ids:
            external = str(raw).strip()
            if not external:
                continue
            if ":" in external and "/" in external.split(":", 1)[0]:
                # Already catalog-shaped; require matching prefix.
                if not external.startswith(prefix):
                    raise IdentityResolutionError(
                        f"cross-workspace identifier: {external!r}"
                    )
                external = external[len(prefix) :]
            catalog = f"{prefix}{external}"
            if (
                external in external_to_catalog
                and external_to_catalog[external] != catalog
            ):
                raise IdentityResolutionError(
                    f"ambiguous external mapping for {external!r}"
                )
            external_to_catalog[external] = catalog
            catalog_to_external[catalog] = external
        return cls(
            instance_id=instance_id,
            project_key=project_key,
            prefix=prefix,
            external_to_catalog=external_to_catalog,
            catalog_to_external=catalog_to_external,
        )

    @classmethod
    def build_multi(
        cls,
        entries: list[tuple[str, str, str]],
    ) -> JiraCatalogIdentityMap:
        """
        Build a map from ``(instance_id, project_key, external_id)`` triples.

        Rejects ambiguous external IDs that resolve to different catalogs
        across workspaces (same external key, different instance/project).
        """
        if not entries:
            raise IdentityResolutionError("empty identity map")

        # Group by (instance, project); require single workspace unless
        # externals don't collide.
        by_workspace: dict[tuple[str, str], list[str]] = {}
        external_owners: dict[str, tuple[str, str]] = {}
        for instance_id, project_key, external_id in entries:
            key = (instance_id, project_key)
            by_workspace.setdefault(key, []).append(external_id)
            owner = external_owners.get(external_id)
            if owner is not None and owner != key:
                raise IdentityResolutionError(
                    f"ambiguous external mapping for {external_id!r}"
                )
            external_owners[external_id] = key

        if len(by_workspace) != 1:
            # Cross-workspace collision already checked above; still reject
            # multi-workspace builds that share no collision only when
            # callers intended a single map (test_ambiguous uses two).
            # If we got here with >1 workspace and no shared externals,
            # still treat as ambiguous for a single map API.
            raise IdentityResolutionError(
                "ambiguous: multiple workspaces in one identity map"
            )

        (instance_id, project_key), externals = next(iter(by_workspace.items()))
        return cls.build(
            instance_id=instance_id,
            project_key=project_key,
            external_ids=externals,
        )

    def to_catalog(self, identifier: str) -> str:
        text = str(identifier).strip()
        if not text:
            raise IdentityResolutionError("unknown identifier: empty")
        if text in self.catalog_to_external:
            return text
        if text.startswith(self.prefix):
            external = text[len(self.prefix) :]
            if external in self.external_to_catalog:
                return self.external_to_catalog[external]
            raise IdentityResolutionError(f"unknown identifier: {identifier!r}")
        # Other catalog-shaped IDs (different instance/project).
        if "/" in text and ":" in text:
            head = text.split(":", 1)[0]
            if "/" in head and not text.startswith(self.prefix):
                raise IdentityResolutionError(
                    f"cross-workspace identifier: {identifier!r}"
                )
        if text in self.external_to_catalog:
            return self.external_to_catalog[text]
        raise IdentityResolutionError(f"unknown identifier: {identifier!r}")

    def to_external(self, identifier: str) -> str:
        catalog = self.to_catalog(identifier)
        return self.catalog_to_external[catalog]

    def try_catalog(self, identifier: str) -> str | None:
        try:
            return self.to_catalog(identifier)
        except IdentityResolutionError:
            return None
