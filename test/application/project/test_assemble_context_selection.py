"""AssembleProjectContext purpose selection seams (#674)."""

from __future__ import annotations

import pytest

from application.artifact.lookup import LookupArtifacts
from application.errors import ApplicationValidationError
from application.project.assemble_context import (
    AssembleProjectContext,
    AssembleProjectContextRequest,
)
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ContextAssignment
from domain.knowledge import SourceReference
from domain.project.context_bundle import BUILT_IN_PURPOSE_ANSWER
from domain.project.errors import ProjectInputError
from domain.project.selection_policy import (
    AssertionRule,
    ContextRoleBudget,
    ContextSelectionPolicy,
    ContextSelectionPolicyRegistry,
)
from domain.relationship.models import VERIFICATION_VERIFIED
from infrastructure.project.token_counter import CharacterTokenCounter
from test.application.project.test_assemble_context import (
    _ChunkReader,
    _Index,
    _RecordingLookup,
    _RecordingRels,
    _RecordingRetrieve,
    _assoc,
    _caller,
    _catalog_doc,
    _descriptor,
    _ref,
    _view,
)
from test.document_doubles import InMemoryDocumentCatalog


def _policy_test_design() -> ContextSelectionPolicy:
    return ContextSelectionPolicy(
        purpose="test_design",
        contexts={
            "business": ContextRoleBudget(("behaviour",)),
            "api_contract": ContextRoleBudget(("behaviour",)),
            "frontend": ContextRoleBudget(("behaviour", "implementation")),
            "backend": ContextRoleBudget(("behaviour", "implementation")),
            "operations": ContextRoleBudget(()),
            "testing": ContextRoleBudget(("coverage", "conventions")),
            "documentation": ContextRoleBudget(("behaviour", "conventions")),
        },
        claim_roles=("behaviour",),
        assertion_rules=(
            AssertionRule(
                relation_type="implements",
                label="implementation_evidence",
                origins=frozenset(
                    {"provider_declared", "human_confirmed", "inferred"}
                ),
                verifications=frozenset({VERIFICATION_VERIFIED}),
            ),
            AssertionRule(relation_type="references", label="mention"),
        ),
        query_seed_limit=8,
    )


def _registry(*policies: ContextSelectionPolicy) -> ContextSelectionPolicyRegistry:
    return ContextSelectionPolicyRegistry.from_policies(policies)


def _build_with_registry(
    registry: ContextSelectionPolicyRegistry | None,
    *,
    read_ok: bool = True,
    index: _Index | None = None,
    catalog: InMemoryDocumentCatalog | None = None,
    chunks: _ChunkReader | None = None,
    rels: _RecordingRels | None = None,
    retrieve: _RecordingRetrieve | None = None,
    memory=None,
    project_ids: tuple[str, ...] = ("prj_proj",),
):
    index = index or _Index()
    catalog = catalog or InMemoryDocumentCatalog()
    chunks = chunks or _ChunkReader()
    rels = rels or _RecordingRels()
    retrieve = retrieve or _RecordingRetrieve()
    lookup_inner = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda _ref: project_ids,
    )
    lookup = _RecordingLookup(inner=lookup_inner)
    use_case = AssembleProjectContext(
        read_check=lambda _caller, _project_id: read_ok,
        lookup=lookup,  # type: ignore[arg-type]
        list_relationships=rels,  # type: ignore[arg-type]
        retrieve=retrieve,
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=chunks,
        associations_for=lambda _ref, _pid: (_assoc(),),
        memory=memory,
        max_input_length=100,
        policies=registry,
    )
    return use_case, lookup, retrieve, rels


def _seed_story_and_test(
    index: _Index, catalog: InMemoryDocumentCatalog, chunks: _ChunkReader
) -> None:
    story = _descriptor("jira:PROJ-123", "PROJ-123", title="Cancel unpaid order")
    test = ArtifactDescriptor(
        reference=_ref("repo:cancel_order.robot", "repo"),
        revision="r1",
        kind=ArtifactKind.AUTOMATED_TEST,
        contexts=(ContextAssignment("testing", "rule_xray_test"),),
        external_keys=("cancel_order.robot", "PROJ-140"),
        title="cancel_order.robot",
    )
    ops = ArtifactDescriptor(
        reference=_ref("repo:Dockerfile", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("operations", "role_default"),),
        external_keys=("Dockerfile",),
        title="Dockerfile",
    )
    index.upsert(story)
    index.upsert(test)
    index.upsert(ops)
    for descriptor in (story, test, ops):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = (
            descriptor.title or descriptor.reference.source_id
        )


def test_registry_rejects_answer_purpose() -> None:
    with pytest.raises(ProjectInputError, match="answer"):
        ContextSelectionPolicy(
            purpose="answer",
            contexts={"business": ContextRoleBudget(("behaviour",))},
        )


def test_registry_rejects_duplicate_purpose() -> None:
    policy = _policy_test_design()
    with pytest.raises(ProjectInputError, match="duplicate"):
        ContextSelectionPolicyRegistry.from_policies((policy, policy))


def test_unknown_purpose_fails_validation() -> None:
    use_case, *_ = _build_with_registry(_registry(_policy_test_design()))
    with pytest.raises(ApplicationValidationError, match="purpose"):
        use_case.execute(
            AssembleProjectContextRequest(
                project_id="prj_proj",
                caller=_caller(),
                anchors=("PROJ-123",),
                purpose="not_a_purpose",
            )
        )


def test_answer_works_with_empty_registry() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    use_case, *_ = _build_with_registry(
        ContextSelectionPolicyRegistry(policies={}),
        index=index,
        catalog=catalog,
        chunks=chunks,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose=BUILT_IN_PURPOSE_ANSWER,
        )
    )
    assert bundle.purpose == BUILT_IN_PURPOSE_ANSWER
    assert len(bundle.anchors) == 1
    assert bundle.anchors[0].context_evidence == (
        bundle.anchors[0].context_evidence[0],
    )
    assert bundle.anchors[0].context_evidence[0].context == "business"
    assert bundle.anchors[0].context_evidence[0].evidence_roles == ()


def test_answer_rejects_nonempty_contexts_narrowing() -> None:
    use_case, *_ = _build_with_registry(_registry(_policy_test_design()))
    with pytest.raises(ApplicationValidationError, match="contexts"):
        use_case.execute(
            AssembleProjectContextRequest(
                project_id="prj_proj",
                caller=_caller(),
                anchors=("PROJ-123",),
                purpose=BUILT_IN_PURPOSE_ANSWER,
                contexts=("business",),
            )
        )


def test_retrieve_passes_policy_included_contexts_before_limit() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123", title="Cancel unpaid order")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    retrieve = _RecordingRetrieve()
    use_case, _, recording, _ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        retrieve=retrieve,
    )
    use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            query="cancel order",
        )
    )
    assert recording.last_request is not None
    assert recording.last_request.contexts == _policy_test_design().included_contexts()
    assert "operations" not in recording.last_request.contexts
    assert "testing" in recording.last_request.contexts


def test_retrieve_passes_request_contexts_subset_before_limit() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123", title="Cancel unpaid order")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    retrieve = _RecordingRetrieve()
    use_case, _, recording, _ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        retrieve=retrieve,
    )
    use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            query="cancel order",
            contexts=("testing",),
        )
    )
    assert recording.last_request is not None
    assert recording.last_request.contexts == ("testing",)


def test_retrieve_omits_contexts_for_answer_purpose() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123", title="Cancel unpaid order")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    retrieve = _RecordingRetrieve()
    use_case, _, recording, _ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        retrieve=retrieve,
    )
    use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose=BUILT_IN_PURPOSE_ANSWER,
            query="cancel order",
        )
    )
    assert recording.last_request is not None
    assert recording.last_request.contexts == ()


def test_assertion_rule_accepts_provider_prefixed_relation_type() -> None:
    rule = AssertionRule(
        relation_type="jira:Implements",
        label="implementation_evidence",
    )
    assert rule.relation_type == "jira:Implements"


def test_two_hop_step_accepts_provider_prefixed_relation_type() -> None:
    from domain.project.selection_policy import TwoHopPathStep

    step = TwoHopPathStep(
        relation_type="jira:Implements",
        direction="outward",
    )
    assert step.relation_type == "jira:Implements"


def test_assertion_rule_rejects_invalid_relation_type() -> None:
    with pytest.raises(ProjectInputError, match="relation_type"):
        AssertionRule(relation_type="Implements", label="bad")


def test_test_design_applies_per_context_evidence_roles() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    _seed_story_and_test(index, catalog, chunks)
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    _view(
                        relationship_id="rel-test",
                        relation_type="tests",
                        neighbour_id="repo:cancel_order.robot",
                        neighbour_key="cancel_order.robot",
                        neighbour_type="repo",
                    ),
                    _view(
                        relationship_id="rel-ops",
                        relation_type="relates_to",
                        neighbour_id="repo:Dockerfile",
                        neighbour_key="Dockerfile",
                        neighbour_type="repo",
                    ),
                )
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            token_budget=4000,
        )
    )
    assert bundle.purpose == "test_design"
    story = bundle.anchors[0]
    assert story.context_evidence
    assert story.context_evidence[0].context == "business"
    assert story.context_evidence[0].evidence_roles == ("behaviour",)

    testing_items = [
        item
        for item in (
            *bundle.anchors,
            *bundle.verified_related,
            *bundle.retrieved_evidence,
        )
        if any(m.context == "testing" for m in item.context_evidence)
    ]
    assert testing_items
    for item in testing_items:
        for membership in item.context_evidence:
            if membership.context == "testing":
                assert membership.evidence_roles == ("coverage", "conventions")
                assert "behaviour" not in membership.evidence_roles

    ops_items = [
        item
        for item in (
            *bundle.anchors,
            *bundle.verified_related,
            *bundle.retrieved_evidence,
        )
        if item.source_id == "repo:Dockerfile"
        or any(m.context == "operations" for m in item.context_evidence)
    ]
    assert ops_items == []
    assert "operations" not in bundle.context_groups
    assert "business" in bundle.context_groups
    assert "testing" in bundle.context_groups


def test_synthetic_non_software_delivery_purpose_works() -> None:
    lab = ContextSelectionPolicy(
        purpose="lab_review",
        contexts={
            "specimen": ContextRoleBudget(("observation",)),
            "protocol": ContextRoleBudget(("observation", "method")),
        },
    )
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    artifact = ArtifactDescriptor(
        reference=SourceReference("lab:S-1", "lab"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("specimen", "role_default"),),
        external_keys=("S-1",),
        title="Specimen 1",
    )
    index.upsert(artifact)
    catalog.upsert(_catalog_doc(artifact.reference))
    chunks.texts[artifact.reference] = "specimen notes"
    use_case, *_ = _build_with_registry(
        _registry(lab),
        index=index,
        catalog=catalog,
        chunks=chunks,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("S-1",),
            purpose="lab_review",
        )
    )
    assert bundle.purpose == "lab_review"
    assert bundle.anchors[0].context_evidence[0].evidence_roles == ("observation",)


def _conventions_only_policy() -> ContextSelectionPolicy:
    """AC13 test-double: conventions only; business excluded; no behaviour."""
    return ContextSelectionPolicy(
        purpose="project_profile_double",
        contexts={
            "frontend": ContextRoleBudget(("conventions",)),
            "backend": ContextRoleBudget(("conventions",)),
            "operations": ContextRoleBudget(("conventions",)),
            "testing": ContextRoleBudget(("conventions",)),
            "api_contract": ContextRoleBudget(("conventions",)),
            "documentation": ContextRoleBudget(("conventions",)),
            "business": ContextRoleBudget(()),
        },
    )


def test_conventions_only_policy_excludes_business_and_behaviour() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    backend = ArtifactDescriptor(
        reference=_ref("repo:orders/cancel.py", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/cancel.py",),
        title="cancel.py",
    )
    index.upsert(story)
    index.upsert(backend)
    for descriptor in (story, backend):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = descriptor.title or "x"
    use_case, *_ = _build_with_registry(
        _registry(_conventions_only_policy()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    _view(
                        relationship_id="rel-be",
                        relation_type="references",
                        neighbour_id="repo:orders/cancel.py",
                        neighbour_key="orders/cancel.py",
                        neighbour_type="repo",
                    ),
                )
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="project_profile_double",
        )
    )
    assert bundle.anchors == () or all(
        not any(m.context == "business" for m in item.context_evidence)
        for item in bundle.anchors
    )
    assert "business" not in bundle.context_groups
    for item in (*bundle.anchors, *bundle.verified_related):
        for membership in item.context_evidence:
            assert "behaviour" not in membership.evidence_roles
            assert membership.evidence_roles == ("conventions",) or membership.context != "backend"
    assert "backend" in bundle.context_groups
    roles = {
        role
        for entries in bundle.context_groups.values()
        for entry in entries
        for role in entry.evidence_roles
    }
    assert roles == {"conventions"}
    assert "behaviour" not in roles


def test_pack_disabled_only_answer_works() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    use_case, *_ = _build_with_registry(
        ContextSelectionPolicyRegistry(policies={}),
        index=index,
        catalog=catalog,
        chunks=chunks,
    )
    ok = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose=BUILT_IN_PURPOSE_ANSWER,
        )
    )
    assert ok.anchors
    with pytest.raises(ApplicationValidationError, match="purpose"):
        use_case.execute(
            AssembleProjectContextRequest(
                project_id="prj_proj",
                caller=_caller(),
                anchors=("PROJ-123",),
                purpose="test_design",
            )
        )


def test_caller_identity_does_not_change_bundle_with_same_allowlist() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
    )
    request_a = AssembleProjectContextRequest(
        project_id="prj_proj",
        caller=_caller(),
        anchors=("PROJ-123",),
        purpose="test_design",
    )
    from domain.auth.principal import Principal
    from domain.project.access import ProjectAccessCaller

    request_b = AssembleProjectContextRequest(
        project_id="prj_proj",
        caller=ProjectAccessCaller(
            principal=Principal(user_id="usr_2", username="bob"),
            workspace_id="ws-a",
        ),
        anchors=("PROJ-123",),
        purpose="test_design",
    )
    assert "user_role" not in AssembleProjectContextRequest.__dataclass_fields__
    assert "role" not in AssembleProjectContextRequest.__dataclass_fields__
    a = use_case.execute(request_a)
    b = use_case.execute(request_b)
    assert a.anchors == b.anchors
    assert a.context_groups == b.context_groups
    assert a.verified_related == b.verified_related


def test_unauthorized_project_denied_before_selection() -> None:
    from domain.project.errors import ProjectAccessDeniedError

    use_case, lookup, retrieve, rels = _build_with_registry(
        _registry(_policy_test_design()),
        read_ok=False,
    )
    with pytest.raises(ProjectAccessDeniedError):
        use_case.execute(
            AssembleProjectContextRequest(
                project_id="prj_proj",
                caller=_caller(),
                anchors=("PROJ-123",),
                purpose="test_design",
            )
        )
    assert lookup.calls == 0
    assert retrieve.calls == 0
    assert rels.calls == 0


def test_cross_project_neighbour_excluded_under_policy() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    foreign = ArtifactDescriptor(
        reference=_ref("jira:PAY-123", "jira"),
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PAY-123",),
        title="PAY",
    )
    index.upsert(story)
    index.upsert(foreign)
    catalog.upsert(_catalog_doc(story.reference))
    catalog.upsert(_catalog_doc(foreign.reference))
    chunks.texts[story.reference] = "story"
    chunks.texts[foreign.reference] = "pay"

    def associations_for(ref: SourceReference, project_id: str):
        if ref.source_id == "jira:PAY-123":
            return ()
        return (_assoc(project_id),)

    from application.artifact.lookup import LookupArtifacts
    from application.project.assemble_context import AssembleProjectContext
    from infrastructure.project.token_counter import CharacterTokenCounter
    from test.application.project.test_assemble_context import _RecordingLookup

    lookup_inner = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda ref: (
            () if ref.source_id == "jira:PAY-123" else ("prj_proj",)
        ),
    )
    lookup = _RecordingLookup(inner=lookup_inner)
    rels = _RecordingRels(
        views_by_key={
            "PROJ-123": (
                _view(
                    relationship_id="rel-pay",
                    relation_type="relates_to",
                    neighbour_id="jira:PAY-123",
                    neighbour_key="PAY-123",
                ),
            )
        }
    )
    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=lookup,  # type: ignore[arg-type]
        list_relationships=rels,  # type: ignore[arg-type]
        retrieve=_RecordingRetrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=chunks,
        associations_for=associations_for,
        policies=_registry(_policy_test_design()),
        max_input_length=100,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
        )
    )
    ids = {item.source_id for item in (*bundle.anchors, *bundle.verified_related)}
    assert "jira:PAY-123" not in ids
    for entries in bundle.context_groups.values():
        for entry in entries:
            assert entry.item_key[1] != "jira:PAY-123"


def _sd_assertion_rules() -> tuple[AssertionRule, ...]:
    return (
        AssertionRule(
            relation_type="implements",
            label="implementation_evidence",
            origins=frozenset({"provider_declared", "human_confirmed", "inferred"}),
            verifications=frozenset({VERIFICATION_VERIFIED}),
        ),
        AssertionRule(relation_type="references", label="mention"),
    )


def _policy_requirement_status() -> ContextSelectionPolicy:
    return ContextSelectionPolicy(
        purpose="requirement_status",
        contexts={
            "business": ContextRoleBudget(("behaviour",)),
            "api_contract": ContextRoleBudget(("behaviour",)),
            "frontend": ContextRoleBudget(("implementation",)),
            "backend": ContextRoleBudget(("implementation",)),
            "operations": ContextRoleBudget(("implementation",)),
            "testing": ContextRoleBudget(("coverage",)),
            "documentation": ContextRoleBudget(("behaviour",)),
        },
        claim_roles=("behaviour",),
        assertion_rules=_sd_assertion_rules(),
        query_seed_limit=8,
    )


def _policy_implementation_context() -> ContextSelectionPolicy:
    from domain.project.selection_policy import TwoHopPath, TwoHopPathStep

    return ContextSelectionPolicy(
        purpose="implementation_context",
        contexts={
            "business": ContextRoleBudget(("behaviour",)),
            "api_contract": ContextRoleBudget(("behaviour",)),
            "frontend": ContextRoleBudget(("implementation", "conventions")),
            "backend": ContextRoleBudget(("implementation", "conventions")),
            "operations": ContextRoleBudget(("implementation", "conventions")),
            "testing": ContextRoleBudget(("coverage", "conventions")),
            "documentation": ContextRoleBudget(("behaviour",)),
        },
        claim_roles=(),
        assertion_rules=_sd_assertion_rules(),
        two_hop_paths=(
            TwoHopPath(
                steps=(
                    TwoHopPathStep(
                        relation_type="references",
                        direction="outward",
                        endpoint_contexts=frozenset({"api_contract"}),
                    ),
                    TwoHopPathStep(
                        relation_type="references",
                        direction="inward",
                        endpoint_contexts=frozenset({"frontend", "backend"}),
                    ),
                ),
                anchor_contexts=frozenset({"business"}),
            ),
        ),
        derived_sections=("technology_profile",),
        query_seed_limit=8,
    )


def test_multi_context_item_in_both_groups_budgeted_once() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    dual = ArtifactDescriptor(
        reference=_ref("repo:orders.md", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(
            ContextAssignment("documentation", "role_default"),
            ContextAssignment("backend", "rule_path"),
        ),
        external_keys=("orders.md",),
        title="orders.md",
    )
    index.upsert(story)
    index.upsert(dual)
    for descriptor in (story, dual):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "x" * 40
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    _view(
                        relationship_id="rel-doc",
                        relation_type="describes",
                        neighbour_id="repo:orders.md",
                        neighbour_key="orders.md",
                        neighbour_type="repo",
                    ),
                )
            }
        ),
    )
    from infrastructure.project.token_counter import CharacterTokenCounter

    counter = CharacterTokenCounter()
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            token_budget=4000,
        )
    )
    dual_items = [
        item
        for item in (*bundle.anchors, *bundle.verified_related)
        if item.source_id == "repo:orders.md"
    ]
    assert len(dual_items) == 1
    item = dual_items[0]
    contexts = {m.context for m in item.context_evidence}
    assert contexts == {"documentation", "backend"}
    assert "documentation" in bundle.context_groups
    assert "backend" in bundle.context_groups
    doc_keys = {entry.item_key for entry in bundle.context_groups["documentation"]}
    be_keys = {entry.item_key for entry in bundle.context_groups["backend"]}
    key = (item.source_type, item.source_id, item.chunk_index, item.item_id)
    assert key in doc_keys and key in be_keys
    # Budget once: item text counted a single time in section usage.
    section_cost = sum(counter.count(i.text) for i in bundle.verified_related)
    assert section_cost == sum(
        counter.count(i.text) for i in {item_identity(i) : i for i in bundle.verified_related}.values()
    )


def item_identity(item):
    return (item.source_type, item.source_id, item.chunk_index, item.item_id)


def test_requirement_status_never_labels_references_as_implementation_evidence() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    code = ArtifactDescriptor(
        reference=_ref("repo:orders/cancel.py", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/cancel.py",),
        title="cancel.py",
    )
    index.upsert(story)
    index.upsert(code)
    for descriptor in (story, code):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "code"
    use_case, *_ = _build_with_registry(
        _registry(_policy_requirement_status()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    _view(
                        relationship_id="rel-ref",
                        relation_type="references",
                        neighbour_id="repo:orders/cancel.py",
                        neighbour_key="orders/cancel.py",
                        neighbour_type="repo",
                    ),
                )
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="requirement_status",
        )
    )
    related = [item for item in bundle.verified_related if item.source_id == "repo:orders/cancel.py"]
    assert related
    assert related[0].assertion == "mention"
    assert related[0].assertion != "implementation_evidence"


def test_implementation_context_declares_derived_sections_and_two_hop_metadata() -> None:
    policy = _policy_implementation_context()
    assert policy.derived_sections == ("technology_profile",)
    assert policy.claim_roles == ()
    assert policy.query_seed_limit == 8
    assert len(policy.two_hop_paths) == 1
    registry = _registry(
        _policy_test_design(),
        policy,
        _policy_requirement_status(),
    )
    assert set(registry.policies) == {
        "test_design",
        "implementation_context",
        "requirement_status",
    }


def test_retrieved_only_assertion_without_relation() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    hit_ref = _ref("repo:button.tsx", "repo")
    hit = ArtifactDescriptor(
        reference=hit_ref,
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("button.tsx",),
        title="button",
    )
    index.upsert(story)
    index.upsert(hit)
    catalog.upsert(_catalog_doc(story.reference))
    catalog.upsert(_catalog_doc(hit.reference))
    chunks.texts[story.reference] = "story"
    chunks.texts[hit.reference] = "button"
    from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata

    retrieve = _RecordingRetrieve(
        hits=(
            ScoredChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(hit_ref, title="button"),
                    index=0,
                    content="button",
                ),
                score=0.9,
            ),
        )
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        retrieve=retrieve,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            query="cancel button",
        )
    )
    retrieved = [item for item in bundle.retrieved_evidence if item.source_id == "repo:button.tsx"]
    assert retrieved
    assert retrieved[0].assertion == "retrieved_only"


def test_every_selected_item_carries_context_role_association_revision() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    _seed_story_and_test(index, catalog, chunks)
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    _view(
                        relationship_id="rel-test",
                        relation_type="tests",
                        neighbour_id="repo:cancel_order.robot",
                        neighbour_key="cancel_order.robot",
                        neighbour_type="repo",
                    ),
                )
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
        )
    )
    for item in (*bundle.anchors, *bundle.verified_related):
        assert item.context_evidence
        assert item.association
        assert item.revision
        for membership in item.context_evidence:
            assert membership.context
            assert membership.reason
            assert membership.evidence_roles


def test_contexts_narrowing_subset_and_rejects_outside() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    backend = ArtifactDescriptor(
        reference=_ref("repo:orders/cancel.py", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/cancel.py",),
        title="cancel.py",
    )
    frontend = ArtifactDescriptor(
        reference=_ref("repo:button.tsx", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("button.tsx",),
        title="button",
    )
    index.upsert(story)
    index.upsert(backend)
    index.upsert(frontend)
    for descriptor in (story, backend, frontend):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "text"
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    _view(
                        relationship_id="rel-be",
                        relation_type="references",
                        neighbour_id="repo:orders/cancel.py",
                        neighbour_key="orders/cancel.py",
                        neighbour_type="repo",
                    ),
                    _view(
                        relationship_id="rel-fe",
                        relation_type="references",
                        neighbour_id="repo:button.tsx",
                        neighbour_key="button.tsx",
                        neighbour_type="repo",
                    ),
                )
            }
        ),
    )
    with pytest.raises(ApplicationValidationError, match="contexts"):
        use_case.execute(
            AssembleProjectContextRequest(
                project_id="prj_proj",
                caller=_caller(),
                anchors=("PROJ-123",),
                purpose="test_design",
                contexts=("backend", "not_a_context"),
            )
        )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            contexts=("backend",),
        )
    )
    # Story is business-only → dropped under backend narrowing.
    assert all(
        item.source_id != "jira:PROJ-123" or item.context_evidence
        for item in bundle.anchors
    )
    assert bundle.anchors == () or not any(
        m.context == "business" for item in bundle.anchors for m in item.context_evidence
    )
    ids = {item.source_id for item in bundle.verified_related}
    assert "repo:orders/cancel.py" in ids
    assert "repo:button.tsx" not in ids
    assert "frontend" not in bundle.context_groups
    assert "backend" in bundle.context_groups


def test_declared_two_hop_path_from_anchors_only() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = ArtifactDescriptor(
        reference=_ref("jira:PROJ-123", "jira"),
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PROJ-123",),
        title="story",
    )
    api = ArtifactDescriptor(
        reference=_ref("repo:openapi.yaml#cancelOrder", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("api_contract", "openapi_to_api_contract"),),
        external_keys=("cancelOrder", "openapi.yaml#cancelOrder"),
        title="cancelOrder",
    )
    frontend = ArtifactDescriptor(
        reference=_ref("repo:lib/api/orders.ts", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("lib/api/orders.ts",),
        title="orders.ts",
    )
    for descriptor in (story, api, frontend):
        index.upsert(descriptor)
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = descriptor.title or "x"

    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED

    def endpoint(
        source_id,
        contexts,
        *,
        source_type="repo",
        key=None,
        part_key=None,
    ):
        # Match ListArtifactRelationships: resolved artifacts have key=None.
        return RelationshipEndpointView(
            kind="artifact",
            key=key,
            source_type=source_type,
            source_id=source_id,
            part_key=part_key,
            contexts=contexts,
        )

    story_ep = endpoint(
        "jira:PROJ-123", ("business",), source_type="jira", key="PROJ-123"
    )
    api_ep = endpoint(
        "repo:openapi.yaml#cancelOrder",
        ("api_contract",),
        part_key="cancelOrder",
    )
    fe_ep = endpoint("repo:lib/api/orders.ts", ("frontend",))

    hop1 = RelationshipView(
        relationship_id="rel-story-api",
        project_id="prj_proj",
        relation_type="references",
        direction="outward",
        subject=story_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="jira",
                source_id="jira:PROJ-123",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    # From API: inward references from frontend (frontend references API).
    hop2 = RelationshipView(
        relationship_id="rel-fe-api",
        project_id="prj_proj",
        relation_type="references",
        direction="inward",
        subject=fe_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:lib/api/orders.ts",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    # Undeclared third hop neighbour should not be followed from frontend.
    other = ArtifactDescriptor(
        reference=_ref("repo:deep.ts", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("deep.ts",),
        title="deep",
    )
    index.upsert(other)
    catalog.upsert(_catalog_doc(other.reference))
    chunks.texts[other.reference] = "deep"
    deep_ep = endpoint("repo:deep.ts", ("frontend",))
    third = RelationshipView(
        relationship_id="rel-deep",
        project_id="prj_proj",
        relation_type="references",
        direction="outward",
        subject=fe_ep,
        object=deep_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:lib/api/orders.ts",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    rels = _RecordingRels(
        views_by_key={
            "PROJ-123": (hop1,),
            # Second hop is listed by midpoint part_key (production path).
            "cancelOrder": (hop2,),
            "lib/api/orders.ts": (hop2, third),
        }
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_implementation_context()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=rels,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="implementation_context",
        )
    )
    ids = {item.source_id for item in (*bundle.anchors, *bundle.verified_related)}
    assert "repo:lib/api/orders.ts" in ids
    assert "repo:deep.ts" not in ids
    fe_items = [
        item
        for item in bundle.verified_related
        if item.source_id == "repo:lib/api/orders.ts"
    ]
    assert fe_items
    assert fe_items[0].assertion == "mention"


def test_two_hop_not_followed_without_policy_path() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    api = ArtifactDescriptor(
        reference=_ref("repo:openapi.yaml#cancelOrder", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("api_contract", "rule"),),
        external_keys=("cancelOrder",),
        title="cancelOrder",
    )
    frontend = ArtifactDescriptor(
        reference=_ref("repo:lib/api/orders.ts", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("lib/api/orders.ts",),
        title="orders.ts",
    )
    for descriptor in (story, api, frontend):
        index.upsert(descriptor)
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "x"
    # test_design has no two-hop paths — frontend reachable only via 2nd hop must not appear.
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED

    story_ep = RelationshipEndpointView(
        kind="artifact",
        key="PROJ-123",
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    api_ep = RelationshipEndpointView(
        kind="artifact",
        key="cancelOrder",
        source_type="repo",
        source_id="repo:openapi.yaml#cancelOrder",
        part_key=None,
        contexts=("api_contract",),
    )
    fe_ep = RelationshipEndpointView(
        kind="artifact",
        key="lib/api/orders.ts",
        source_type="repo",
        source_id="repo:lib/api/orders.ts",
        part_key=None,
        contexts=("frontend",),
    )
    hop1 = RelationshipView(
        relationship_id="rel-story-api",
        project_id="prj_proj",
        relation_type="references",
        direction="outward",
        subject=story_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="jira",
                source_id="jira:PROJ-123",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    hop2 = RelationshipView(
        relationship_id="rel-fe-api",
        project_id="prj_proj",
        relation_type="references",
        direction="inward",
        subject=fe_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:lib/api/orders.ts",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (hop1,),
                "cancelOrder": (hop1, hop2),
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
        )
    )
    ids = {item.source_id for item in (*bundle.anchors, *bundle.verified_related)}
    assert "repo:openapi.yaml#cancelOrder" in ids
    assert "repo:lib/api/orders.ts" not in ids


def test_answer_preserves_retrieval_order_under_equal_weights() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    hits = []
    for source_id, score in (
        ("repo:z_best.md", 0.95),
        ("repo:m_mid.md", 0.5),
        ("repo:a_worst.md", 0.1),
    ):
        ref = _ref(source_id, "repo")
        descriptor = ArtifactDescriptor(
            reference=ref,
            revision="r1",
            kind=ArtifactKind.DOCUMENT,
            contexts=(ContextAssignment("documentation", "role_default"),),
            external_keys=(source_id.split(":", 1)[1],),
            title=source_id,
        )
        index.upsert(descriptor)
        catalog.upsert(_catalog_doc(ref))
        chunks.texts[ref] = "x" * 400
        hits.append((ref, score, "x" * 400))
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata
    from domain.project.context_bundle import (
        SECTION_ANCHORS,
        SECTION_APPROVED_MEMORY,
        SECTION_INFERRED_RELATED,
        SECTION_RETRIEVED_EVIDENCE,
        SECTION_VERIFIED_RELATED,
    )

    retrieve = _RecordingRetrieve(
        hits=tuple(
            ScoredChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(ref, title=ref.source_id),
                    index=0,
                    content=text,
                ),
                score=score,
            )
            for ref, score, text in hits
        )
    )
    use_case, *_ = _build_with_registry(
        ContextSelectionPolicyRegistry(policies={}),
        index=index,
        catalog=catalog,
        chunks=chunks,
        retrieve=retrieve,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose=BUILT_IN_PURPOSE_ANSWER,
            query="cancel",
            # ~100 tokens/hit; retrieved share ≈ 200 → keep best two only.
            token_budget=250,
            section_weights={
                SECTION_ANCHORS: 0.05,
                SECTION_VERIFIED_RELATED: 0.05,
                SECTION_RETRIEVED_EVIDENCE: 0.9,
                SECTION_APPROVED_MEMORY: 0.0,
                SECTION_INFERRED_RELATED: 0.0,
            },
        )
    )
    retrieved_ids = [item.source_id for item in bundle.retrieved_evidence]
    assert retrieved_ids == ["repo:z_best.md", "repo:m_mid.md"]


def test_inward_implements_uses_canonical_relation_for_assertion() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    code = ArtifactDescriptor(
        reference=_ref("repo:orders/impl.py", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/impl.py",),
        title="impl",
    )
    index.upsert(story)
    index.upsert(code)
    for descriptor in (story, code):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "code"
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED

    story_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    code_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:orders/impl.py",
        part_key=None,
        contexts=("backend",),
    )
    # Display name is the inverse; canonical stays implements.
    view = RelationshipView(
        relationship_id="rel-impl",
        project_id="prj_proj",
        relation_type="inverse_of:implements",
        direction="inward",
        subject=code_ep,
        object=story_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:orders/impl.py",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="implements",
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_requirement_status()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(views_by_key={"PROJ-123": (view,)}),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="requirement_status",
        )
    )
    related = [
        item
        for item in bundle.verified_related
        if item.source_id == "repo:orders/impl.py"
    ]
    assert related
    assert related[0].assertion == "implementation_evidence"
    assert related[0].relation_type == "inverse_of:implements"


def test_pack_purpose_keeps_approved_memory() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    index.upsert(story)
    catalog.upsert(_catalog_doc(story.reference))
    chunks.texts[story.reference] = "story"
    from domain.project.ports import ApprovedMemoryItem
    from test.application.project.test_assemble_context import _FakeMemory

    memory = _FakeMemory(
        items=(
            ApprovedMemoryItem(
                item_id="mem-1",
                text="approved decision",
                review_state="current",
            ),
        )
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_test_design()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        memory=memory,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="test_design",
            token_budget=10_000,
        )
    )
    assert len(bundle.approved_memory) == 1
    assert bundle.approved_memory[0].item_id == "mem-1"
    assert bundle.approved_memory[0].assertion is None
    assert bundle.anchors[0].assertion is None


def test_unverified_first_hop_skipped_without_include_inferred() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = ArtifactDescriptor(
        reference=_ref("jira:PROJ-123", "jira"),
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PROJ-123",),
        title="story",
    )
    api = ArtifactDescriptor(
        reference=_ref("repo:openapi.yaml#cancelOrder", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("api_contract", "openapi_to_api_contract"),),
        external_keys=("cancelOrder",),
        title="cancelOrder",
    )
    frontend = ArtifactDescriptor(
        reference=_ref("repo:lib/api/orders.ts", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("lib/api/orders.ts",),
        title="orders.ts",
    )
    for descriptor in (story, api, frontend):
        index.upsert(descriptor)
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "x"
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import (
        FRESHNESS_CURRENT,
        VERIFICATION_UNVERIFIED,
        VERIFICATION_VERIFIED,
    )

    story_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    api_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:openapi.yaml#cancelOrder",
        part_key="cancelOrder",
        contexts=("api_contract",),
    )
    fe_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:lib/api/orders.ts",
        part_key=None,
        contexts=("frontend",),
    )
    hop1 = RelationshipView(
        relationship_id="rel-story-api",
        project_id="prj_proj",
        relation_type="references",
        direction="outward",
        subject=story_ep,
        object=api_ep,
        origin="inferred",
        verification=VERIFICATION_UNVERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=0.4,
        evidence=(
            RelationshipEvidenceView(
                source_type="jira",
                source_id="jira:PROJ-123",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    hop2 = RelationshipView(
        relationship_id="rel-fe-api",
        project_id="prj_proj",
        relation_type="references",
        direction="inward",
        subject=fe_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:lib/api/orders.ts",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_implementation_context()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={"PROJ-123": (hop1,), "cancelOrder": (hop2,)}
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="implementation_context",
            include_inferred=False,
        )
    )
    ids = {item.source_id for item in (*bundle.verified_related, *bundle.inferred_related)}
    assert "repo:lib/api/orders.ts" not in ids


def test_merged_edges_keep_per_edge_assertion_label() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    code = ArtifactDescriptor(
        reference=_ref("repo:orders/cancel.py", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/cancel.py",),
        title="cancel",
    )
    index.upsert(story)
    index.upsert(code)
    for descriptor in (story, code):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "code"
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED

    story_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    code_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:orders/cancel.py",
        part_key=None,
        contexts=("backend",),
    )

    def edge(relationship_id, relation_type, origin, *, confidence=1.0):
        return RelationshipView(
            relationship_id=relationship_id,
            project_id="prj_proj",
            relation_type=relation_type,
            direction="outward",
            subject=story_ep,
            object=code_ep,
            origin=origin,
            verification=VERIFICATION_VERIFIED,
            freshness=FRESHNESS_CURRENT,
            confidence=confidence,
            evidence=(
                RelationshipEvidenceView(
                    source_type="jira",
                    source_id="jira:PROJ-123",
                    revision="r1",
                    locator="link",
                    extractor_id="x",
                ),
            ),
            decision_actor=None,
            decision_at=None,
            canonical_relation_type=relation_type,
        )

    use_case, *_ = _build_with_registry(
        _registry(_policy_requirement_status()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    # Lower confidence so references sorts first; merge must
                    # still keep the implements assertion from its own edge.
                    edge("rel-impl", "implements", "inferred", confidence=0.8),
                    edge("rel-ref", "references", "deterministic"),
                )
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="requirement_status",
        )
    )
    related = [
        item
        for item in bundle.verified_related
        if item.source_id == "repo:orders/cancel.py"
    ]
    assert len(related) == 1
    assert related[0].assertion == "implementation_evidence"


def test_assertion_merge_ranks_by_policy_rule_order() -> None:
    """Pack labels beat core generics; rule order beats later pack labels."""
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    code = ArtifactDescriptor(
        reference=_ref("repo:orders/cancel.py", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/cancel.py",),
        title="cancel",
    )
    index.upsert(story)
    index.upsert(code)
    for descriptor in (story, code):
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "code"
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED

    policy = ContextSelectionPolicy(
        purpose="requirement_status",
        contexts={
            "business": ContextRoleBudget(("behaviour",)),
            "backend": ContextRoleBudget(("implementation",)),
        },
        assertion_rules=(
            AssertionRule(relation_type="tests", label="coverage_evidence"),
            AssertionRule(relation_type="references", label="mention"),
        ),
    )
    story_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    code_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:orders/cancel.py",
        part_key=None,
        contexts=("backend",),
    )

    def edge(relationship_id, relation_type, confidence=1.0):
        return RelationshipView(
            relationship_id=relationship_id,
            project_id="prj_proj",
            relation_type=relation_type,
            direction="outward",
            subject=story_ep,
            object=code_ep,
            origin="provider_declared",
            verification=VERIFICATION_VERIFIED,
            freshness=FRESHNESS_CURRENT,
            confidence=confidence,
            evidence=(
                RelationshipEvidenceView(
                    source_type="jira",
                    source_id="jira:PROJ-123",
                    revision="r1",
                    locator="link",
                    extractor_id="x",
                ),
            ),
            decision_actor=None,
            decision_at=None,
            canonical_relation_type=relation_type,
        )

    use_case, *_ = _build_with_registry(
        _registry(policy),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (
                    edge("rel-tests", "tests", confidence=0.5),
                    edge("rel-blocks", "blocks", confidence=1.0),
                    edge("rel-ref", "references", confidence=0.9),
                )
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="requirement_status",
        )
    )
    related = [
        item
        for item in bundle.verified_related
        if item.source_id == "repo:orders/cancel.py"
    ]
    assert related
    assert related[0].assertion == "coverage_evidence"


def test_include_inferred_does_not_block_later_verified_two_hop() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = ArtifactDescriptor(
        reference=_ref("jira:PROJ-123", "jira"),
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PROJ-123",),
        title="story",
    )
    api = ArtifactDescriptor(
        reference=_ref("repo:openapi.yaml#cancelOrder", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("api_contract", "openapi_to_api_contract"),),
        external_keys=("cancelOrder",),
        title="cancelOrder",
    )
    frontend = ArtifactDescriptor(
        reference=_ref("repo:lib/api/orders.ts", "repo"),
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("frontend", "role_default"),),
        external_keys=("lib/api/orders.ts",),
        title="orders.ts",
    )
    for descriptor in (story, api, frontend):
        index.upsert(descriptor)
        catalog.upsert(_catalog_doc(descriptor.reference))
        chunks.texts[descriptor.reference] = "x"
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.relationship.models import (
        FRESHNESS_CURRENT,
        VERIFICATION_UNVERIFIED,
        VERIFICATION_VERIFIED,
    )

    story_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    api_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:openapi.yaml#cancelOrder",
        part_key="cancelOrder",
        contexts=("api_contract",),
    )
    fe_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:lib/api/orders.ts",
        part_key=None,
        contexts=("frontend",),
    )
    one_hop = RelationshipView(
        relationship_id="rel-one-hop",
        project_id="prj_proj",
        relation_type="relates_to",
        direction="outward",
        subject=story_ep,
        object=fe_ep,
        origin="inferred",
        verification=VERIFICATION_UNVERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=0.9,
        evidence=(
            RelationshipEvidenceView(
                source_type="jira",
                source_id="jira:PROJ-123",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="relates_to",
    )
    hop1 = RelationshipView(
        relationship_id="rel-story-api",
        project_id="prj_proj",
        relation_type="references",
        direction="outward",
        subject=story_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="jira",
                source_id="jira:PROJ-123",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    hop2 = RelationshipView(
        relationship_id="rel-fe-api",
        project_id="prj_proj",
        relation_type="references",
        direction="inward",
        subject=fe_ep,
        object=api_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:lib/api/orders.ts",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="references",
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_implementation_context()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (one_hop, hop1),
                "cancelOrder": (hop2,),
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123",),
            purpose="implementation_context",
            include_inferred=True,
        )
    )
    verified_ids = {item.source_id for item in bundle.verified_related}
    assert "repo:lib/api/orders.ts" in verified_ids
    fe = next(
        item
        for item in bundle.verified_related
        if item.source_id == "repo:lib/api/orders.ts"
    )
    assert fe.assertion == "mention"


def test_linked_anchor_keeps_assertion_and_inherits_to_retrieved_chunk() -> None:
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    chunks = _ChunkReader()
    story = _descriptor("jira:PROJ-123", "PROJ-123")
    code_ref = _ref("repo:orders/impl.py", "repo")
    code = ArtifactDescriptor(
        reference=code_ref,
        revision="r1",
        kind=ArtifactKind.DOCUMENT,
        contexts=(ContextAssignment("backend", "role_default"),),
        external_keys=("orders/impl.py", "impl.py"),
        title="impl",
    )
    index.upsert(story)
    index.upsert(code)
    catalog.upsert(_catalog_doc(story.reference))
    catalog.upsert(_catalog_doc(code_ref))
    chunks.texts[story.reference] = "story"
    chunks.texts[code_ref] = "impl"
    from application.relationship.list import (
        RelationshipEndpointView,
        RelationshipEvidenceView,
        RelationshipView,
    )
    from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata
    from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED

    story_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="jira",
        source_id="jira:PROJ-123",
        part_key=None,
        contexts=("business",),
    )
    code_ep = RelationshipEndpointView(
        kind="artifact",
        key=None,
        source_type="repo",
        source_id="repo:orders/impl.py",
        part_key=None,
        contexts=("backend",),
    )
    view = RelationshipView(
        relationship_id="rel-impl",
        project_id="prj_proj",
        relation_type="implements",
        direction="outward",
        subject=code_ep,
        object=story_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="repo",
                source_id="repo:orders/impl.py",
                revision="r1",
                locator="link",
                extractor_id="x",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="implements",
    )
    # From story: inward implements (code implements story).
    inward = RelationshipView(
        relationship_id="rel-impl",
        project_id="prj_proj",
        relation_type="inverse_of:implements",
        direction="inward",
        subject=code_ep,
        object=story_ep,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=view.evidence,
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="implements",
    )
    retrieve = _RecordingRetrieve(
        hits=(
            ScoredChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(code_ref, title="impl"),
                    index=4,
                    content="chunk-4",
                ),
                score=0.9,
            ),
        )
    )
    use_case, *_ = _build_with_registry(
        _registry(_policy_requirement_status()),
        index=index,
        catalog=catalog,
        chunks=chunks,
        retrieve=retrieve,
        rels=_RecordingRels(
            views_by_key={
                "PROJ-123": (inward,),
                "impl.py": (view,),
                "orders/impl.py": (view,),
            }
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-123", "impl.py"),
            purpose="requirement_status",
            query="impl",
            token_budget=10_000,
        )
    )
    code_anchor = next(
        item for item in bundle.anchors if item.source_id == "repo:orders/impl.py"
    )
    assert code_anchor.assertion == "implementation_evidence"
    retrieved = [
        item
        for item in bundle.retrieved_evidence
        if item.source_id == "repo:orders/impl.py"
    ]
    assert retrieved
    assert retrieved[0].assertion == "implementation_evidence"
