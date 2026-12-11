"""Kinds and stages tracked in #322 (ADR 0019 §4, §12).

A stage is reported only when the pipeline actually enters it. New connectors
or packs add words by registering on the same registry at composition time.
"""

from __future__ import annotations

from application.progress.vocabulary import ProgressVocabularyRegistry

CONNECTOR_SYNC = "connector_sync"
DOCUMENT_INGEST = "document_ingest"
CHAT_TURN = "chat_turn"

CONNECTOR_SYNC_STAGES = (
    "listing",
    "syncing_document",
    "chunking",
    "embedding",
    "indexing",
    "reconciling",
    "finalizing",
)
DOCUMENT_INGEST_STAGES = (
    "validating",
    "parsing",
    "chunking",
    "embedding",
    "indexing",
    "finalizing",
)
CHAT_TURN_STAGES = (
    "routing",
    "clarifying",
    "retrieving",
    "planning_tool",
    "awaiting_approval",
    "running_tool",
    "generating",
)


def register_default_vocabulary(registry: ProgressVocabularyRegistry) -> None:
    """Register the connector sync, document ingest, and chat turn vocabularies."""
    registry.register(CONNECTOR_SYNC, CONNECTOR_SYNC_STAGES)
    registry.register(DOCUMENT_INGEST, DOCUMENT_INGEST_STAGES)
    registry.register(CHAT_TURN, CHAT_TURN_STAGES)
