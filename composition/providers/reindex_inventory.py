"""Composition helper for deployment embedding reindex inventory (#521)."""

from __future__ import annotations

from application.chunking import CHUNKER_VERSION
from application.providers.embedding_identity import processing_embedding_model_field
from application.providers.list_workspaces_needing_embedding_reindex import (
    ListWorkspacesNeedingEmbeddingReindex,
)
from composition.providers.runtime import build_workspace_ai_runtime
from composition.providers.stores import require_catalog_sql_path
from domain.knowledge import ProcessingProfile
from infrastructure.catalog.workspace_fingerprint_inventory import (
    SqlWorkspaceFingerprintInventory,
)
from infrastructure.config import Settings


def list_workspaces_needing_embedding_reindex(
    settings: Settings,
    *,
    workspace_id: str = "inventory",
) -> tuple[str, ...]:
    """Return workspace ids whose READY indexes mismatch the current shared embedding.

    Uses process-global chunk settings plus deployment-resolved embedding identity.
    """
    path = require_catalog_sql_path(settings)
    runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)
    embedding_model = processing_embedding_model_field(runtime.resolved("embedding"))
    profile = ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=settings.chunking.chunk_size,
        chunk_overlap=settings.chunking.chunk_overlap,
        embedding_model=embedding_model,
    )
    return ListWorkspacesNeedingEmbeddingReindex(
        inventory=SqlWorkspaceFingerprintInventory(path)
    ).execute(profile)
