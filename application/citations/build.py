"""Assemble Citation values from retrieved ScoredChunk hits."""

from collections.abc import Sequence

from application.contracts import Citation
from application.cross_workspace.retrieve import workspace_id_from_hit
from application.errors import ApplicationValidationError
from domain.knowledge import ScoredChunk


def build_citations(
    hits: Sequence[ScoredChunk],
    *,
    require_workspace_id: bool = False,
) -> tuple[Citation, ...]:
    """Map each hit to a Citation, preserving order and duplicates.

    Args:
        hits: Ranked retrieval hits with full provenance on each chunk.
        require_workspace_id: When true (cross-workspace path), every citation
            must carry a stamped ``workspace_id``. ``workspace_name`` is always
            ``None`` — never accepted from a caller (#497).

    Returns:
        One Citation per hit. Empty input yields ``()``.

    Raises:
        ApplicationValidationError: ``require_workspace_id`` and a hit lacks
            a stamped workspace id.
    """
    citations: list[Citation] = []
    for hit in hits:
        workspace_id = workspace_id_from_hit(hit)
        if require_workspace_id and not workspace_id:
            raise ApplicationValidationError(
                "workspace_id is required on cross-workspace citations"
            )
        citations.append(
            Citation(
                reference=hit.chunk.reference,
                quote=hit.chunk.content,
                chunk_index=hit.chunk.index,
                workspace_id=workspace_id,
                workspace_name=None,
            )
        )
    return tuple(citations)
