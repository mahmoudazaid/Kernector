"""Evaluation-only Config D runtime probe and landed ingest/compare wiring."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from application.contract_change.access import TrustedWorkspaceAuthorizer
from application.contract_change.compare import (
    CompareAndPersistContractChange,
    CompareContractChangeRequest,
)
from application.contract_change.revisions import (
    IngestContractRevision,
    IngestContractRevisionRequest,
)
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.contract_change.oasdiff_change_source import (
    OasdiffContractChangeSource,
)
from infrastructure.contract_change.profile import IMAGE_REF, PRODUCTION_PROFILE
from infrastructure.contract_change.runner import OfflineOasdiffRunner
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore

EVAL_WORKSPACE_UUID = "733d0000-733d-4733-8733-733d00000001"


class _EvalProjects:
    """Project presence for one evaluation project id."""

    def __init__(self, project_id: str) -> None:
        self._project_id = project_id

    def exists(self, project_id: str) -> bool:
        return project_id == self._project_id


def require_oasdiff_runtime() -> None:
    """Fail closed unless Docker is up and the pinned oasdiff image is local.

    Raises:
        RuntimeError: Docker daemon or pinned image is unavailable.
    """
    try:
        subprocess.run(
            ["docker", "info"],
            check=True,
            capture_output=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Docker runtime unavailable") from exc
    try:
        subprocess.run(
            ["docker", "image", "inspect", IMAGE_REF],
            check=True,
            capture_output=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("pinned oasdiff image is not present locally") from exc


def _media_hint(raw: bytes) -> str:
    stripped = raw.lstrip()
    if stripped.startswith(b"{") or stripped.startswith(b"["):
        return "json"
    return "yaml"


def build_product_callables(
    *,
    project_id: str = "eval-proj",
) -> tuple[Callable[..., dict[str, str]], Callable[..., dict[str, Any]]]:
    """Bind ingest and compare callables to a temporary evaluation SQLite store.

    Args:
        project_id (str): Evaluation project identity.

    Returns:
        tuple: ``(ingest_fn, compare_fn)`` consuming landed #737/#738 APIs.
    """
    workdir = Path(tempfile.mkdtemp(prefix="spike733-config-d-"))
    db_path = workdir / "contract_change.sqlite"
    workspace = EVAL_WORKSPACE_UUID
    caller = ProjectAccessCaller(
        principal=Principal(user_id="eval_733", username="eval733"),
        workspace_id=workspace,
    )
    authorizer = TrustedWorkspaceAuthorizer(workspace)
    revisions = SqlContractRevisionStore(db_path, workspace)
    evidence = SqlChangeEvidenceStore(db_path, workspace)
    normalizer = OfflineSpecificationNormalizer()
    ingest = IngestContractRevision(
        workspace_id=workspace,
        revisions=revisions,
        normalizer=normalizer,
        projects=_EvalProjects(project_id),
        authorizer=authorizer,
    )
    compare = CompareAndPersistContractChange(
        workspace_id=workspace,
        revisions=revisions,
        normalizer=normalizer,
        source=OasdiffContractChangeSource(OfflineOasdiffRunner()),
        evidence_store=evidence,
        authorizer=authorizer,
        profile=PRODUCTION_PROFILE,
    )

    def ingest_fn(
        *,
        document_bytes: bytes,
        contract_id: str,
        source_id: str,
    ) -> dict[str, str]:
        result = ingest.execute(
            IngestContractRevisionRequest(
                project_id=project_id,
                contract_id=contract_id,
                original_bytes=document_bytes,
                source_type="upload",
                source_id=source_id,
                caller=caller,
                media_hint=_media_hint(document_bytes),  # type: ignore[arg-type]
                declared_format="unknown",
                locator=source_id,
            )
        )
        return {"revision_id": result.revision.revision_id}

    def compare_fn(
        *,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
    ) -> dict[str, Any]:
        result = compare.execute(
            CompareContractChangeRequest(
                project_id=project_id,
                contract_id=contract_id,
                baseline_revision_id=baseline_revision_id,
                candidate_revision_id=candidate_revision_id,
                comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id,
                caller=caller,
            )
        )
        evidence_obj = result.evidence
        changes = ()
        if evidence_obj is not None:
            changes = tuple(
                getattr(item, "change_id", None) or getattr(item, "id", str(item))
                for item in evidence_obj.changes
            )
        classification = None
        if evidence_obj is not None:
            classification = str(evidence_obj.classification.value)
        return {
            "availability": str(result.availability),
            "finding_count": len(changes),
            "change_ids": [str(item) for item in changes],
            "classification": classification,
            "retryable": result.retryable,
            "baseline_revision_id": baseline_revision_id,
            "candidate_revision_id": candidate_revision_id,
        }

    return ingest_fn, compare_fn
