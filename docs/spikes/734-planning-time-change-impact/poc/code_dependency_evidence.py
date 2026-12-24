"""Evaluation-only typed code-dependency evidence.

This contract is independent of Jira, requirement, and test impact kinds.
It does not change production citation validation or ALLOWED_IMPACT_KINDS.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from contracts.cases import ALLOWED_IMPACT_KINDS

EVAL_CODE_DEPENDENCY_KIND = "code_dependency"
_REQUIRED_FIELDS = (
    "repository",
    "revision",
    "source_file",
    "target_file",
    "source_symbol",
    "target_symbol",
    "relationship",
    "direction",
    "graph_path",
    "provenance",
    "supporting_references",
)


@dataclass(frozen=True, slots=True)
class CodeDependencyEvidence:
    """One typed code-dependency relationship for evaluation scoring.

    Args:
        repository (str): Source repository identifier.
        revision (str): Indexed revision, usually a git SHA.
        file (str): Repository-relative source file kept for older eval tests.
        symbol (str): Symbol or registration label.
        relationship (str): Relationship name such as ``registers`` or ``imports``.
        source (str): Relationship source identity.
        target (str): Relationship target identity.
        provenance (str): Retrieval or extraction provenance.
        direction (str): ``forward``, ``reverse``, or ``undirected``.
        source_references (tuple[str, ...]): Supporting source locations.
        source_file (str): Relationship source file.
        target_file (str): Relationship target file.
        source_symbol (str): Relationship source symbol.
        target_symbol (str): Relationship target symbol.
        graph_path (str): Indexed graph artifact path or identifier.
        supporting_references (tuple[str, ...]): Additional supporting references.
    """

    repository: str
    revision: str
    file: str
    symbol: str
    relationship: str
    source: str
    target: str
    provenance: str
    direction: str
    source_references: tuple[str, ...]
    source_file: str = ""
    target_file: str = ""
    source_symbol: str = ""
    target_symbol: str = ""
    graph_path: str = ""
    supporting_references: tuple[str, ...] = ()

    def as_record(self) -> dict[str, Any]:
        """Return a JSON-serializable evidence record."""
        payload = asdict(self)
        payload["kind"] = EVAL_CODE_DEPENDENCY_KIND
        payload["source_references"] = list(self.source_references)
        payload["supporting_references"] = list(
            self.supporting_references or self.source_references
        )
        if not payload.get("source_file"):
            payload["source_file"] = self.file
        if not payload.get("target_file"):
            payload["target_file"] = self.file
        if not payload.get("source_symbol"):
            payload["source_symbol"] = self.symbol
        if not payload.get("target_symbol"):
            payload["target_symbol"] = self.symbol or Path(self.file).name
        return payload


def production_kind_rejected(kind: str) -> bool:
    """Return True when a kind is not a production citation impact kind.

    Args:
        kind (str): Candidate impact kind.

    Returns:
        bool: True when the production contract would reject the kind.
    """
    return kind not in ALLOWED_IMPACT_KINDS


def assert_not_jira_target(target_id: str) -> None:
    """Fail closed when a file path is presented as a Jira work-item target.

    Args:
        target_id (str): Candidate work-item identifier.

    Raises:
        ValueError: The identifier looks like a source file path.
    """
    text = target_id.replace("\\", "/")
    if "/" in text or text.endswith((".py", ".js", ".ts", ".json")):
        raise ValueError("file paths are not Jira work-item identifiers")


def graphify_hit_to_code_dependency(
    *,
    repository: str,
    revision: str,
    file: str,
    symbol: str,
    relationship: str,
    location: str,
    provenance: str,
    direction: str = "forward",
    source_file: str = "",
    target_file: str = "",
    source_symbol: str = "",
    target_symbol: str = "",
    graph_path: str = "",
    supporting_references: tuple[str, ...] | list[str] | None = None,
) -> CodeDependencyEvidence:
    """Build evaluation evidence from a Graphify or extractor hit.

    Args:
        repository (str): Source repository identifier.
        revision (str): Indexed revision.
        file (str): Repository-relative source file.
        symbol (str): Retrieved symbol or file label.
        relationship (str): Relationship or retrieval origin.
        location (str): Source location such as ``L12``.
        provenance (str): Command or extractor name.
        direction (str): Relationship direction. Defaults to ``forward``.
        source_file (str): Relationship source file. Defaults to ``file``.
        target_file (str): Relationship target file. Defaults to ``file``.
        source_symbol (str): Relationship source symbol. Defaults to ``symbol``.
        target_symbol (str): Relationship target symbol.
        graph_path (str): Graph artifact path used for retrieval.
        supporting_references (tuple[str, ...] | list[str] | None): Extra references.

    Returns:
        CodeDependencyEvidence: Typed evaluation record.
    """
    resolved_source_file = source_file or file
    resolved_target_file = target_file or file
    resolved_source_symbol = source_symbol or symbol
    resolved_target_symbol = target_symbol or symbol
    source = (
        f"{resolved_source_file}:{location}" if location else resolved_source_file
    )
    target = (
        f"{resolved_target_file}:{resolved_target_symbol}"
        if resolved_target_symbol
        else resolved_target_file
    )
    refs = tuple(supporting_references) if supporting_references else (source,)
    return CodeDependencyEvidence(
        repository=repository,
        revision=revision,
        file=file,
        symbol=symbol,
        relationship=relationship or "retrieved",
        source=source,
        target=target,
        provenance=provenance,
        direction=direction,
        source_references=(source,),
        source_file=resolved_source_file,
        target_file=resolved_target_file,
        source_symbol=resolved_source_symbol,
        target_symbol=resolved_target_symbol,
        graph_path=graph_path,
        supporting_references=refs,
    )


def records_from_hits(
    hits: Iterable[dict[str, Any]],
    *,
    revisions: dict[str, str],
) -> list[dict[str, Any]]:
    """Convert hit dictionaries into typed code-dependency records.

    Args:
        hits (Iterable[dict[str, Any]]): Retrieval hits with file provenance.
        revisions (dict[str, str]): Repository id to revision mapping.

    Returns:
        list[dict[str, Any]]: Evaluation-only code-dependency records.
    """
    records: list[dict[str, Any]] = []
    for hit in hits:
        repository = str(hit.get("repo_id") or hit.get("repository") or "")
        file = str(hit.get("source_file") or hit.get("file") or "")
        if not file:
            continue
        extra_refs = hit.get("supporting_references") or hit.get("source_references")
        evidence = graphify_hit_to_code_dependency(
            repository=repository,
            revision=revisions.get(repository, str(hit.get("revision") or "")),
            file=file,
            symbol=str(hit.get("label") or hit.get("symbol") or ""),
            relationship=str(hit.get("relation") or hit.get("origin") or "retrieved"),
            location=str(hit.get("location") or ""),
            provenance=str(
                hit.get("command")
                or hit.get("provenance")
                or hit.get("origin")
                or "graphify"
            ),
            direction=str(hit.get("direction") or "forward"),
            source_file=str(hit.get("source_file") or file),
            target_file=str(hit.get("target_file") or file),
            source_symbol=str(hit.get("source_symbol") or hit.get("label") or ""),
            target_symbol=str(
                hit.get("target_symbol") or hit.get("label") or hit.get("symbol") or ""
            ),
            graph_path=str(hit.get("graph_path") or hit.get("graph") or ""),
            supporting_references=(
                tuple(str(item) for item in extra_refs) if extra_refs else None
            ),
        )
        records.append(evidence.as_record())
    return records


def validate_code_dependency_evidence(record: dict[str, Any]) -> dict[str, Any]:
    """Validate one evaluation-only code-dependency record independently.

    This validator does not call production citation validation and does not
    accept Jira or test-case impact kinds.

    Args:
        record (dict[str, Any]): Candidate evidence record.

    Returns:
        dict[str, Any]: ``ok`` flag and validation errors.
    """
    errors: list[str] = []
    kind = str(record.get("kind") or "")
    if kind != EVAL_CODE_DEPENDENCY_KIND:
        errors.append("kind must be code_dependency")
    if kind in ALLOWED_IMPACT_KINDS:
        errors.append("code_dependency must remain outside production impact kinds")
    for field in _REQUIRED_FIELDS:
        value = record.get(field)
        if field == "supporting_references":
            if not value:
                errors.append("supporting_references required")
            continue
        if value is None or (isinstance(value, str) and not value.strip()):
            errors.append(f"{field} missing")
    direction = str(record.get("direction") or "")
    if direction and direction not in {"forward", "reverse", "undirected"}:
        errors.append("direction must be forward, reverse, or undirected")
    source_file = str(record.get("source_file") or "")
    try:
        if source_file:
            assert_not_jira_target(source_file)
    except ValueError:
        pass
    else:
        if source_file:
            errors.append("source_file must be a file path, not a Jira identifier")
    return {"ok": not errors, "errors": errors, "kind": kind}


def validate_jira_requirement_evidence(record: dict[str, Any]) -> dict[str, Any]:
    """Reject code-dependency records presented as Jira requirement evidence.

    Args:
        record (dict[str, Any]): Candidate Jira or requirement evidence.

    Returns:
        dict[str, Any]: ``ok`` flag and validation errors.
    """
    errors: list[str] = []
    kind = str(record.get("kind") or record.get("impact_kind") or "")
    if kind == EVAL_CODE_DEPENDENCY_KIND:
        errors.append("code_dependency is not Jira requirement evidence")
    target = str(record.get("target_id") or record.get("work_item_id") or "")
    if target:
        try:
            assert_not_jira_target(target)
        except ValueError:
            errors.append("file paths are not Jira work-item identifiers")
    return {"ok": not errors, "errors": errors, "kind": kind}


def validate_test_case_evidence(record: dict[str, Any]) -> dict[str, Any]:
    """Reject code-dependency records presented as test-case evidence.

    Args:
        record (dict[str, Any]): Candidate test-case evidence.

    Returns:
        dict[str, Any]: ``ok`` flag and validation errors.
    """
    errors: list[str] = []
    kind = str(record.get("kind") or record.get("impact_kind") or "")
    if kind == EVAL_CODE_DEPENDENCY_KIND:
        errors.append("code_dependency is not test-case evidence")
    return {"ok": not errors, "errors": errors, "kind": kind}
