"""Typed catalog refresh / adapter failures (#533)."""

from __future__ import annotations


class CatalogSnapshotError(RuntimeError):
    """Provider catalog snapshot could not be established (fail closed)."""

    def __init__(self, message: str = "provider catalog snapshot unavailable") -> None:
        super().__init__(message)


class CatalogEndpointError(CatalogSnapshotError):
    """A required catalog endpoint failed or returned unusable data."""


class CatalogSchemaError(CatalogSnapshotError):
    """Top-level catalog payload failed schema validation."""
