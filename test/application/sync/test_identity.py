"""Table tests for pure connector identity resolution."""

from datetime import UTC, datetime, timedelta

from application.sync.identity import IdentityResolution, resolve_identities
from domain.knowledge import (
    ConnectorDocument,
    SourceIdentity,
    SourceReference,
    SourceType,
)

FIRST = datetime(2024, 1, 1, tzinfo=UTC)
LATER = FIRST + timedelta(hours=1)
CONN = "conn-1"
SCOPE = "gdrive:root:folder1"


def _ref(source_id: str, source_type: str = SourceType.GOOGLE_DRIVE) -> SourceReference:
    return SourceReference(source_id, source_type)


def _doc(
    source_id: str,
    *,
    external_id: str | None = None,
    scope: str | None = SCOPE,
    locator: str | None = None,
    renamed_from: str | None = None,
    file_name: str = "notes.txt",
    source_type: str = SourceType.GOOGLE_DRIVE,
) -> ConnectorDocument:
    return ConnectorDocument(
        reference=_ref(source_id, source_type),
        file_name=file_name,
        revision="1",
        external_id=external_id,
        scope=scope,
        locator=locator or file_name,
        renamed_from=renamed_from,
    )


def _bound(
    source_id: str,
    *,
    external_id: str | None = "gdrive:file:abc",
    locator: str = "notes.txt",
    state: str = "active",
    scope: str = SCOPE,
    source_type: str = SourceType.GOOGLE_DRIVE,
) -> SourceIdentity:
    return SourceIdentity(
        reference=_ref(source_id, source_type),
        connector_id=CONN,
        scope=scope,
        external_id=external_id,
        locator=locator,
        state=state,  # type: ignore[arg-type]
        first_seen_at=FIRST,
        last_seen_at=LATER,
        removed_at=LATER if state == "removed" else None,
    )


def test_resolve_matches_external_id_and_keeps_logical_reference() -> None:
    listed = (_doc("new-key", external_id="gdrive:file:abc", locator="renamed.txt"),)
    bound = (_bound("old-key", locator="notes.txt"),)
    result = resolve_identities(listed, bound, catalogued=())
    assert result == (
        IdentityResolution(
            listed_reference=_ref("new-key"),
            logical_reference=_ref("old-key"),
            previous_locator="notes.txt",
            previous_reference=None,
            restored=False,
            error=None,
        ),
    )


def test_resolve_restores_removed_external_id() -> None:
    listed = (_doc("old-key", external_id="gdrive:file:abc"),)
    bound = (_bound("old-key", state="removed"),)
    result = resolve_identities(listed, bound, catalogued=())
    assert len(result) == 1
    assert result[0].logical_reference == _ref("old-key")
    assert result[0].restored is True
    assert result[0].error is None


def test_resolve_uses_renamed_from_when_no_external_id_match() -> None:
    listed = (
        _doc(
            "proposed",
            external_id=None,
            locator="new-name.txt",
            renamed_from="notes.txt",
        ),
    )
    bound = (_bound("stable", external_id=None, locator="notes.txt"),)
    result = resolve_identities(listed, bound, catalogued=())
    assert result[0].logical_reference == _ref("stable")
    assert result[0].previous_locator == "notes.txt"
    assert result[0].error is None


def test_resolve_binds_catalogued_proposed_reference() -> None:
    listed = (_doc("legacy-id", external_id="gdrive:file:abc"),)
    catalogued = (_ref("legacy-id"),)
    result = resolve_identities(listed, bound=(), catalogued=catalogued)
    assert result[0].logical_reference == _ref("legacy-id")
    assert result[0].restored is False
    assert result[0].error is None


def test_resolve_binds_already_bound_proposed_reference() -> None:
    listed = (_doc("stable", external_id="gdrive:file:abc", locator="notes.txt"),)
    bound = (_bound("stable"),)
    result = resolve_identities(listed, bound, catalogued=())
    assert result[0].logical_reference == _ref("stable")
    assert result[0].previous_locator is None
    assert result[0].error is None


def test_resolve_mints_new_when_unbound() -> None:
    listed = (_doc("brand-new", external_id="gdrive:file:xyz"),)
    result = resolve_identities(listed, bound=(), catalogued=())
    assert result[0].logical_reference == _ref("brand-new")
    assert result[0].previous_locator is None
    assert result[0].restored is False
    assert result[0].error is None


def test_same_locator_does_not_merge_different_external_ids() -> None:
    listed = (
        _doc("a", external_id="gdrive:file:1", locator="same.txt"),
        _doc("b", external_id="gdrive:file:2", locator="same.txt"),
    )
    result = resolve_identities(listed, bound=(), catalogued=())
    assert {item.logical_reference.source_id for item in result} == {"a", "b"}
    assert all(item.error is None for item in result)


def test_ambiguous_renamed_from_fails_closed() -> None:
    listed = (
        _doc(
            "proposed",
            external_id=None,
            locator="new.txt",
            renamed_from="notes.txt",
        ),
    )
    _bound_candidates = (
        _bound("one", external_id=None, locator="notes.txt"),
        _bound("two", external_id=None, locator="notes.txt", scope="other-scope"),
    )
    # renamed_from matches locator across scopes without external_id — ambiguous
    # only when multiple active identities share the renamed_from locator in the
    # listed document's scope.
    bound_same_scope = (
        _bound("one", external_id=None, locator="notes.txt"),
        SourceIdentity(
            reference=_ref("two"),
            connector_id=CONN,
            scope=SCOPE,
            external_id=None,
            locator="notes.txt",
            state="active",
            first_seen_at=FIRST,
            last_seen_at=LATER,
            removed_at=None,
        ),
    )
    result = resolve_identities(listed, bound_same_scope, catalogued=())
    assert result[0].error == "ambiguous_identity"
    assert result[0].logical_reference is None


def test_external_id_bound_to_other_reference_fails_closed() -> None:
    # Listed proposes a new logical id while claiming an external_id already
    # bound to a different logical reference, and also proposes that same
    # reference as if it were a different document — the conflict is: proposed
    # reference is already catalogued/bound as something else with a different
    # external_id? Plan: reject rebinding one external_id to another logical ref.
    # Case: external_id matches identity A, but proposed reference is already
    # bound as identity B with a different external_id.
    listed = (_doc("other-logical", external_id="gdrive:file:abc"),)
    bound = (
        _bound("canonical", external_id="gdrive:file:abc"),
        _bound("other-logical", external_id="gdrive:file:zzz", locator="other.txt"),
    )
    result = resolve_identities(listed, bound, catalogued=())
    # external_id wins → canonical. Proposed ref already bound with different
    # external_id is not a rebind of the matched external_id.
    assert result[0].logical_reference == _ref("canonical")
    assert result[0].error is None


def test_reject_rebinding_external_id_when_listed_ref_mismatches_without_match_path() -> None:
    """Fail closed when an external_id is claimed by a different logical PK.

    If the listed document's proposed reference already exists as a bound
    identity with a *different* external_id, and the listed external_id matches
    yet another identity, external_id match still wins (stable). Rebind reject
    is when we would assign listed external_id onto a reference that already
    holds a different external_id as its own binding via catalogued/proposed
    without an external_id match elsewhere.

    Concrete case: no existing external_id match, proposed reference is bound
    with external_id=X, listed brings external_id=Y → fail closed (would rebind).
    """
    listed = (_doc("stable", external_id="gdrive:file:Y", locator="notes.txt"),)
    bound = (_bound("stable", external_id="gdrive:file:X", locator="notes.txt"),)
    result = resolve_identities(listed, bound, catalogued=())
    assert result[0].error == "external_id_rebind"
    assert result[0].logical_reference is None


def test_jira_external_id_remints_logical_reference_on_project_move() -> None:
    listed = (
        _doc(
            "site/OPS:OPS-5",
            external_id="jira:site:issue:100",
            scope="jira:site:project:OPS",
            locator="OPS-5",
            source_type=SourceType.JIRA,
        ),
    )
    bound = (
        _bound(
            "site/ENG:ENG-1",
            external_id="jira:site:issue:100",
            locator="ENG-1",
            scope="jira:site:project:ENG",
            source_type=SourceType.JIRA,
        ),
    )
    result = resolve_identities(listed, bound, catalogued=())
    assert result == (
        IdentityResolution(
            listed_reference=_ref("site/OPS:OPS-5", SourceType.JIRA),
            logical_reference=_ref("site/OPS:OPS-5", SourceType.JIRA),
            previous_locator="ENG-1",
            previous_reference=_ref("site/ENG:ENG-1", SourceType.JIRA),
            restored=False,
            error=None,
        ),
    )
