"""Evaluation-only citation grounding for typed code-dependency claims.

Production ``ALLOWED_IMPACT_KINDS`` and ``validate_citations_for_impact`` stay
unchanged. Graphify identifiers remain unauthorized to support Jira,
requirement, or test claims. This module scores an explicit evaluation
contract only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from contracts.cases import ALLOWED_IMPACT_KINDS
from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    canonicalize_identifier,
)
from poc.code_dependency_evidence import (
    EVAL_CODE_DEPENDENCY_KIND,
    validate_eval_code_dependency_contract,
)
from poc.source_evidence_verification import verify_relationship_against_source

EVAL_CONTRACT_ID = "kernector.eval.code_dependency_citation.v1"
EVAL_CLAIM_KINDS = frozenset(
    {
        EVAL_CODE_DEPENDENCY_KIND,
        "work_item",
        "requirement",
        "test",
        "cross_source",
    }
)
INDEPENDENT_DOWNSTREAM_KINDS = frozenset({"work_item", "requirement", "test"})
REJECTION_REASONS = (
    "unsupported_evidence_type",
    "invalid_citation_identifier",
    "missing_source_provenance",
    "unsupported_impact_claim",
    "missing_cross_source_relationship",
    "legitimate_abstention",
    "unauthorized_source_reference",
    "evidence_after_cutoff",
    "self_citation",
    "missing_evidence",
    "unverified_relationship",
)


@dataclass(frozen=True, slots=True)
class EvalPredictedClaim:
    """One evaluation-only predicted claim.

    Args:
        kind (str): Evaluation claim kind.
        target_id (str): Claimed target identifier.
        evidence_refs (tuple[str, ...]): Cited evidence identifiers.
        evaluation_contract (str): Explicit evaluation contract identifier.
    """

    kind: str
    target_id: str
    evidence_refs: tuple[str, ...]
    evaluation_contract: str = EVAL_CONTRACT_ID


def _parse_utc(value: str) -> datetime | None:
    """Parse an ISO timestamp into UTC, or return None when invalid.

    Args:
        value (str): Candidate timestamp.

    Returns:
        datetime | None: UTC datetime, or None when parsing fails.
    """
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def classify_rejection(error: str | None, *, kind: str = "") -> str:
    """Map a citation failure to a t153u rejection class.

    Args:
        error (str | None): Validation error text, or None when valid.
        kind (str): Claim kind associated with the failure.

    Returns:
        str: Rejection class from ``REJECTION_REASONS``, or ``accepted``.
    """
    if not error:
        return "accepted"
    text = error.lower()
    if "evaluation contract" in text:
        return "unsupported_evidence_type"
    if "does not resolve" in text:
        return "invalid_citation_identifier"
    if "authorized workspace/project" in text or "not authorized" in text:
        return "unauthorized_source_reference"
    if "after cutoff" in text or "invalid evidence_cutoff" in text:
        return "evidence_after_cutoff"
    if "self-citation" in text:
        return "self_citation"
    if "requires evidence_refs" in text:
        return "missing_evidence"
    if "unverified" in text or "source confirmation" in text:
        return "unverified_relationship"
    if "missing source provenance" in text:
        return "missing_source_provenance"
    if "cannot independently validate" in text:
        return "unsupported_impact_claim"
    if "cross-source" in text or "traceability" in text:
        return "missing_cross_source_relationship"
    if "abstain" in text:
        return "legitimate_abstention"
    if "does not support" in text or kind in INDEPENDENT_DOWNSTREAM_KINDS:
        return "unsupported_impact_claim"
    return "unsupported_evidence_type"


def _require_contract(claim: EvalPredictedClaim) -> None:
    if claim.evaluation_contract != EVAL_CONTRACT_ID:
        raise CitationValidationError(
            f"claim is outside evaluation contract {EVAL_CONTRACT_ID}"
        )
    if claim.kind not in EVAL_CLAIM_KINDS:
        raise CitationValidationError(f"unsupported evaluation claim kind: {claim.kind}")
    if claim.kind == EVAL_CODE_DEPENDENCY_KIND and claim.kind in ALLOWED_IMPACT_KINDS:
        raise CitationValidationError(
            "code_dependency must remain outside production impact kinds"
        )


def index_verified_code_evidence(
    context: CitationContext,
    records: Iterable[Mapping[str, Any]],
    *,
    revision_at: str,
    require_source_verification: bool = True,
) -> CitationContext:
    """Index source-confirmed code evidence for code-dependency claims only.

    Graphify-reported relationships remain candidates until source confirmation.
    Indexed entries support ``code_dependency`` and never Jira, requirement, or
    test kinds.

    Args:
        context (CitationContext): Existing citation context.
        records (Iterable[Mapping[str, Any]]): Candidate code-dependency records.
        revision_at (str): Evidence revision timestamp at or before cutoff.
        require_source_verification (bool): Confirm against repository source.

    Returns:
        CitationContext: Context with verified code evidence indexed.
    """
    index = dict(context.index)
    authorized = set(context.authorized_artifact_ids)
    for raw in records:
        record = dict(raw)
        contract = validate_eval_code_dependency_contract(record)
        if not contract["ok"]:
            continue
        if str(record.get("workspace_id") or "") != context.workspace_id:
            continue
        if str(record.get("project_id") or "") != context.project_id:
            continue
        if require_source_verification:
            verification = verify_relationship_against_source(record)
            if not verification.get("confirmed"):
                continue
            record["verification_status"] = "confirmed"
        elif str(record.get("verification_status") or "") != "confirmed":
            continue
        evidence_id = str(
            record.get("evidence_reference") or record.get("evidence_id") or ""
        ).strip()
        if not evidence_id:
            continue
        supports_targets = {
            evidence_id,
            str(record.get("source_file") or ""),
            str(record.get("target_file") or ""),
            str(record.get("source_symbol") or ""),
            str(record.get("target_symbol") or ""),
            f"{record.get('source_file')}:{record.get('target_file')}",
            f"{record.get('source_file')}->{record.get('target_file')}",
        }
        supports_targets.discard("")
        index[evidence_id] = EvidenceIndexEntry(
            artifact_id=evidence_id,
            workspace_id=context.workspace_id,
            project_id=context.project_id,
            revision_at=revision_at,
            content=(
                f"{record.get('relationship')} {record.get('source_file')}:"
                f"{record.get('source_line_start')}"
            ),
            supports_targets=frozenset(supports_targets),
            supports_kinds=frozenset({EVAL_CODE_DEPENDENCY_KIND}),
        )
        authorized.add(evidence_id)
    return CitationContext(
        workspace_id=context.workspace_id,
        project_id=context.project_id,
        evidence_cutoff_at=context.evidence_cutoff_at,
        authorized_artifact_ids=frozenset(authorized),
        index=index,
        identity_resolver=context.identity_resolver,
    )


def _validate_shared_citation(
    raw_ref: str,
    ref: str,
    *,
    context: CitationContext,
    cutoff,
) -> EvidenceIndexEntry:
    entry = context.index.get(ref)
    if entry is None:
        raise CitationValidationError(f"citation does not resolve: {raw_ref}")
    if (
        entry.workspace_id != context.workspace_id
        or entry.project_id != context.project_id
    ):
        raise CitationValidationError(
            f"citation not in authorized workspace/project: {raw_ref}"
        )
    if ref not in context.authorized_artifact_ids:
        raise CitationValidationError(
            f"caller not authorized to read citation: {raw_ref}"
        )
    revision_at = _parse_utc(entry.revision_at)
    if revision_at is None or revision_at > cutoff:
        raise CitationValidationError(
            f"citation revision after cutoff or invalid: {raw_ref}"
        )
    return entry


def validate_eval_claim_citations(
    claim: EvalPredictedClaim,
    *,
    context: CitationContext,
) -> None:
    """Fail closed unless evaluation citations support the claimed kind.

    Code-dependency claims require verified code evidence. Requirement, Jira,
    and test claims require independent evidence of those kinds. Cross-source
    claims require both verified code evidence and independent downstream
    evidence. A code citation cannot independently prove a Jira, requirement,
    or test claim.

    Args:
        claim (EvalPredictedClaim): Evaluation claim to validate.
        context (CitationContext): Auth, cutoff, and evidence index.

    Raises:
        CitationValidationError: The claim fails closed.
    """
    _require_contract(claim)
    cutoff = _parse_utc(context.evidence_cutoff_at)
    if cutoff is None:
        raise CitationValidationError("invalid evidence_cutoff_at")
    if not claim.evidence_refs:
        raise CitationValidationError("confirmed impact requires evidence_refs")

    target_id = canonicalize_identifier(claim.target_id, context)
    canonical_refs = [
        canonicalize_identifier(raw_ref, context) for raw_ref in claim.evidence_refs
    ]
    entries: list[EvidenceIndexEntry] = []
    for raw_ref, ref in zip(claim.evidence_refs, canonical_refs, strict=True):
        entries.append(
            _validate_shared_citation(raw_ref, ref, context=context, cutoff=cutoff)
        )

    if canonical_refs and all(ref == target_id for ref in canonical_refs):
        raise CitationValidationError(
            f"sole self-citation is insufficient for claimed impact "
            f"({claim.kind}/{claim.target_id})"
        )

    if claim.kind == EVAL_CODE_DEPENDENCY_KIND:
        for raw_ref, entry in zip(claim.evidence_refs, entries, strict=True):
            if (
                target_id not in entry.supports_targets
                or EVAL_CODE_DEPENDENCY_KIND not in entry.supports_kinds
            ):
                raise CitationValidationError(
                    f"citation does not support claimed impact "
                    f"({claim.kind}/{claim.target_id}): {raw_ref}"
                )
        return

    if claim.kind in INDEPENDENT_DOWNSTREAM_KINDS:
        for raw_ref, entry in zip(claim.evidence_refs, entries, strict=True):
            if EVAL_CODE_DEPENDENCY_KIND in entry.supports_kinds and claim.kind not in (
                entry.supports_kinds
            ):
                raise CitationValidationError(
                    f"code evidence cannot independently validate a {claim.kind} "
                    f"claim without traceability: {raw_ref}"
                )
            if (
                target_id not in entry.supports_targets
                or claim.kind not in entry.supports_kinds
            ):
                raise CitationValidationError(
                    f"citation does not support claimed impact "
                    f"({claim.kind}/{claim.target_id}): {raw_ref}"
                )
        return

    has_code = any(EVAL_CODE_DEPENDENCY_KIND in entry.supports_kinds for entry in entries)
    has_independent = any(
        entry.supports_kinds & INDEPENDENT_DOWNSTREAM_KINDS for entry in entries
    )
    if not has_code or not has_independent:
        raise CitationValidationError(
            "cross-source impact requires verified code evidence and "
            "independent downstream traceability"
        )
    for raw_ref, entry in zip(claim.evidence_refs, entries, strict=True):
        supports_code = EVAL_CODE_DEPENDENCY_KIND in entry.supports_kinds
        supports_down = bool(entry.supports_kinds & INDEPENDENT_DOWNSTREAM_KINDS)
        if not supports_code and not supports_down:
            raise CitationValidationError(
                f"citation does not support claimed impact "
                f"({claim.kind}/{claim.target_id}): {raw_ref}"
            )
        if target_id not in entry.supports_targets and not supports_code:
            raise CitationValidationError(
                f"citation does not support claimed impact "
                f"({claim.kind}/{claim.target_id}): {raw_ref}"
            )


def diagnose_eval_claim(
    claim: EvalPredictedClaim,
    *,
    context: CitationContext,
) -> dict[str, Any]:
    """Validate one evaluation claim and classify any rejection.

    Args:
        claim (EvalPredictedClaim): Evaluation claim.
        context (CitationContext): Citation context.

    Returns:
        dict[str, Any]: Validity, error, and rejection class.
    """
    try:
        validate_eval_claim_citations(claim, context=context)
        return {
            "kind": claim.kind,
            "target_id": claim.target_id,
            "valid": True,
            "error": None,
            "rejection_class": "accepted",
        }
    except CitationValidationError as exc:
        error = str(exc)
        return {
            "kind": claim.kind,
            "target_id": claim.target_id,
            "valid": False,
            "error": error,
            "rejection_class": classify_rejection(error, kind=claim.kind),
        }
