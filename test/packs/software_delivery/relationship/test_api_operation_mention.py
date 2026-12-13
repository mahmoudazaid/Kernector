"""api_operation.mention path-shape and overflow guards (#675 review)."""

from __future__ import annotations

from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ContextAssignment
from domain.knowledge import SourceReference
from domain.relationship.matching import (
    MatchLimits,
    MatchRequest,
    ProjectKeyCatalogue,
)
from packs.software_delivery.relationship.matchers.api_operation import (
    ApiOperationMentionMatcher,
)


def _request(content: str, *, max_mentions: int = 50) -> MatchRequest:
    ref = SourceReference("gh/acme/file.ts", "github")
    subject = ArtifactDescriptor(
        reference=ref,
        revision="r1",
        kind=ArtifactKind.CODE_FILE,
        contexts=(ContextAssignment("frontend", "path_rule"),),
    )
    return MatchRequest(
        content=content,
        source=ref,
        revision="r1",
        subject=subject,
        key_catalogue=ProjectKeyCatalogue(keys=(), prefixes=()),
        api_operations=(),
        limits=MatchLimits(
            max_content_bytes=1_000_000,
            max_mentions=max_mentions,
            max_catalogue_entries=10_000,
            max_compiled_pattern_size=10_000,
        ),
    )


def test_skips_prose_method_words_without_path() -> None:
    outcome = ApiOperationMentionMatcher().match(
        _request("Verify GET returns 404 for unknown orders.\n")
    )
    assert outcome.mentions == ()
    assert outcome.diagnostics == ()


def test_strips_trailing_punct_on_unresolved_path() -> None:
    outcome = ApiOperationMentionMatcher().match(
        _request("Refunds go through POST /orders/{id}/refund.\n")
    )
    assert len(outcome.mentions) == 1
    assert outcome.mentions[0].identity == "POST /orders/{}/refund"


def test_overflow_counts_each_mention_once() -> None:
    lines = "\n".join(f"GET /path/{i}" for i in range(5))
    outcome = ApiOperationMentionMatcher().match(
        _request(lines + "\n", max_mentions=3)
    )
    assert outcome.mentions == ()
    assert len(outcome.diagnostics) == 1
    assert outcome.diagnostics[0].code == "mention_overflow"
    assert outcome.diagnostics[0].observed_count == 5
    assert outcome.diagnostics[0].limit == 3
