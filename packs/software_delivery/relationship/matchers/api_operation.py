"""``api_operation.mention``: operationId or METHOD /path mentions (#375)."""

from __future__ import annotations

import re

from domain.relationship.api_paths import normalize_method_path
from domain.relationship.matching import (
    ApiOperationCatalogueEntry,
    MatchDiagnostic,
    MatchMention,
    MatchOutcome,
    MatchRequest,
)

RULE_ID = "api_operation.mention"

_METHOD_PATH = re.compile(
    r"\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD|TRACE)\s+([/`']?/?(?:[^\s`'\"<>]+))"
)
_FETCH_PATH = re.compile(
    r"""fetch\(\s*[`'"]([^`'"]+)[`'"]\s*(?:,\s*\{[^}]*method\s*:\s*["'](\w+)["'])?""",
    re.IGNORECASE | re.DOTALL,
)


class ApiOperationMentionMatcher:
    """Match current API operations by operationId or normalized METHOD /path."""

    @property
    def rule_id(self) -> str:
        return RULE_ID

    def match(self, request: MatchRequest) -> MatchOutcome:
        content = request.content
        byte_len = len(content.encode("utf-8"))
        if byte_len > request.limits.max_content_bytes:
            return MatchOutcome(
                diagnostics=(
                    MatchDiagnostic(
                        code="content_too_large",
                        rule_id=RULE_ID,
                        source=request.source,
                        revision=request.revision,
                        limit=request.limits.max_content_bytes,
                        observed_count=byte_len,
                    ),
                )
            )

        by_op_id = {
            entry.operation_id: entry
            for entry in request.api_operations
            if entry.operation_id
        }
        by_method_path = {
            entry.method_path: entry
            for entry in request.api_operations
            if entry.method_path
        }

        mentions: list[MatchMention] = []
        diagnostics: list[MatchDiagnostic] = []
        seen: set[tuple[str, str]] = set()

        def _path_shaped(raw_path: str) -> bool:
            cleaned = raw_path.strip().strip("`\"'")
            return cleaned.startswith("/")

        def _add(identity: str, line: int, *, resolved: bool) -> None:
            locator = f"line={line}"
            key = (identity, locator)
            if key in seen:
                return
            seen.add(key)
            # Emit a mention even when unresolved so MatchProjectReferences can
            # persist an UnresolvedKey edge for structural conflict detection.
            mentions.append(
                MatchMention(
                    identity=identity,
                    locator=locator,
                    rule_id=RULE_ID,
                    relation_type=None,
                )
            )
            if not resolved:
                diagnostics.append(
                    MatchDiagnostic(
                        code="unresolved_operation",
                        rule_id=RULE_ID,
                        source=request.source,
                        revision=request.revision,
                        locator=locator,
                    )
                )

        # operationId bare mentions
        for op_id in by_op_id:
            for match in re.finditer(rf"\b{re.escape(op_id)}\b", content):
                line = content.count("\n", 0, match.start()) + 1
                _add(op_id, line, resolved=True)

        def _mention_identity(
            entry: ApiOperationCatalogueEntry, fallback: str
        ) -> str:
            if entry.operation_id:
                return entry.operation_id
            if entry.raw_part_key:
                return entry.raw_part_key
            return fallback

        # Explicit METHOD path — look up first; path-shape only gates unresolved.
        for match in _METHOD_PATH.finditer(content):
            method, raw_path = match.group(1), match.group(2)
            identity = normalize_method_path(method, raw_path)
            line = content.count("\n", 0, match.start()) + 1
            entry = by_method_path.get(identity)
            if entry is None:
                if not _path_shaped(raw_path):
                    continue
                _add(identity, line, resolved=False)
            else:
                _add(_mention_identity(entry, identity), line, resolved=True)

        # fetch(`/path`, { method: "POST" })
        for match in _FETCH_PATH.finditer(content):
            raw_path, method = match.group(1), match.group(2) or "GET"
            identity = normalize_method_path(method, raw_path)
            line = content.count("\n", 0, match.start()) + 1
            entry = by_method_path.get(identity)
            if entry is None:
                if not _path_shaped(raw_path):
                    continue
                _add(identity, line, resolved=False)
            else:
                _add(_mention_identity(entry, identity), line, resolved=True)

        # Count each mention once; unresolved diagnostics pair with a mention
        # and must not double-count against max_mentions (#675 review).
        if len(mentions) > request.limits.max_mentions:
            return MatchOutcome(
                diagnostics=(
                    MatchDiagnostic(
                        code="mention_overflow",
                        rule_id=RULE_ID,
                        source=request.source,
                        revision=request.revision,
                        limit=request.limits.max_mentions,
                        observed_count=len(mentions),
                    ),
                )
            )
        return MatchOutcome(
            mentions=tuple(mentions), diagnostics=tuple(diagnostics)
        )
