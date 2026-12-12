"""Offline tests for workspace identity domain types (#592)."""

from __future__ import annotations

import re
import uuid

import pytest

from domain.auth.workspace_identity import (
    RESERVED_WORKSPACE_SLUGS_UNDER_W,
    WorkspaceIdentityError,
    WorkspaceName,
    WorkspaceSlug,
    WorkspaceSlugConflictError,
    WorkspaceSlugGenerationExhausted,
    WorkspaceUuid,
    accept_legacy_workspace_slug,
    generate_unique_workspace_slug,
    is_reserved_workspace_slug,
    new_workspace_uuid,
    parse_workspace_slug,
    parse_workspace_uuid,
    slugify_workspace_name,
    workspace_slug_conflicts_with_occupied,
)


# --- WorkspaceUuid ---


def test_new_workspace_uuid_is_canonical_rfc_9562_uuid_v4() -> None:
    minted = new_workspace_uuid()
    assert isinstance(minted, WorkspaceUuid)
    assert minted.value == minted.value.lower()
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
        minted.value,
    )
    parsed = uuid.UUID(minted.value)
    assert parsed.version == 4
    assert parsed.variant == uuid.RFC_4122


def test_parse_workspace_uuid_accepts_canonical_v4() -> None:
    value = "550e8400-e29b-41d4-a716-446655440000"
    # Force a known v4 with RFC variant for the assertion path
    known = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    result = parse_workspace_uuid(known)
    assert result.value == known


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not-a-uuid",
        "550e8400e29b41d4a716446655440000",  # non-hyphenated
        "550E8400-E29B-41D4-A716-446655440000",  # uppercase
        "{550e8400-e29b-41d4-a716-446655440000}",
        "urn:uuid:550e8400-e29b-41d4-a716-446655440000",
        "550e8400-e29b-11d4-a716-446655440000",  # version 1
        "550e8400-e29b-31d4-a716-446655440000",  # version 3
        "550e8400-e29b-51d4-a716-446655440000",  # version 5
        "aaaaaaaa-bbbb-4ccc-cddd-eeeeeeeeeeee",  # Microsoft variant
        "aaaaaaaa-bbbb-4ccc-0ddd-eeeeeeeeeeee",  # NCS variant
        "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee",  # truncated
        "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeeee",  # too long
    ],
)
def test_parse_workspace_uuid_rejects_invalid(bad: str) -> None:
    with pytest.raises(WorkspaceIdentityError):
        parse_workspace_uuid(bad)


def test_workspace_uuid_value_object_rejects_invalid_in_constructor() -> None:
    with pytest.raises(WorkspaceIdentityError):
        WorkspaceUuid("not-valid")


def test_parse_and_mint_are_separate_entrypoints() -> None:
    minted = new_workspace_uuid()
    parsed = parse_workspace_uuid(minted.value)
    assert parsed == minted
    assert parse_workspace_uuid is not new_workspace_uuid


# --- WorkspaceName ---


def test_workspace_name_trims_and_accepts_valid() -> None:
    name = WorkspaceName.parse("  Acme Corp  ")
    assert name.value == "Acme Corp"


def test_workspace_name_rejects_empty() -> None:
    with pytest.raises(WorkspaceIdentityError):
        WorkspaceName.parse("   ")


def test_workspace_name_rejects_too_long() -> None:
    with pytest.raises(WorkspaceIdentityError):
        WorkspaceName.parse("x" * 129)


@pytest.mark.parametrize(
    "raw",
    [
        "bad\nname",
        "bad\x85name",  # C1 NEL
        "bad\u2028name",  # line separator
        "bad\u2029name",  # paragraph separator
    ],
)
def test_workspace_name_rejects_control_chars(raw: str) -> None:
    with pytest.raises(WorkspaceIdentityError):
        WorkspaceName.parse(raw)


# --- WorkspaceSlug strict / legacy ---


@pytest.mark.parametrize(
    "slug",
    ["acme", "acme-corp", "a", "a1", "workspace-2", "x" * 64],
)
def test_parse_workspace_slug_accepts_strict(slug: str) -> None:
    assert parse_workspace_slug(slug).value == slug


@pytest.mark.parametrize(
    "slug",
    [
        "",
        "Acme",
        "acme_corp",
        "-acme",
        "acme-",
        "acme--corp",
        "acme corp",
        "x" * 65,
        "café",
    ],
)
def test_parse_workspace_slug_rejects_non_strict(slug: str) -> None:
    with pytest.raises(WorkspaceIdentityError):
        parse_workspace_slug(slug)


def test_accept_legacy_preserves_bytes_and_case() -> None:
    raw = "My_Company"
    assert accept_legacy_workspace_slug(raw) == raw


def test_accept_legacy_allows_underscore_and_mixed_case() -> None:
    assert accept_legacy_workspace_slug("Admin_Workspace-1") == "Admin_Workspace-1"


@pytest.mark.parametrize("slug", ["", "bad slug", "x" * 65, "has/slash"])
def test_accept_legacy_rejects_illegal(slug: str) -> None:
    with pytest.raises(WorkspaceIdentityError):
        accept_legacy_workspace_slug(slug)


def test_workspace_slug_vo_is_strict_only() -> None:
    with pytest.raises(WorkspaceIdentityError):
        WorkspaceSlug("My_Company")


# --- slugify ---


def test_slugify_basic_ascii() -> None:
    assert slugify_workspace_name("Acme Corp") == "acme-corp"


def test_slugify_nfkc_and_diacritics() -> None:
    # NFKC compatibility + strip combining marks
    assert slugify_workspace_name("Café") == "cafe"
    assert slugify_workspace_name("Ångström") == "angstrom"


def test_slugify_collapses_and_trims_hyphens() -> None:
    assert slugify_workspace_name("  --Hello___World!!  ") == "hello-world"


def test_slugify_empty_becomes_workspace() -> None:
    assert slugify_workspace_name("!!!") == "workspace"
    assert slugify_workspace_name("   ") == "workspace"


def test_slugify_truncates_without_edge_hyphens() -> None:
    long_name = "a-" * 50 + "end"
    result = slugify_workspace_name(long_name)
    assert len(result) <= 64
    assert not result.startswith("-")
    assert not result.endswith("-")
    assert parse_workspace_slug(result)


def test_slugify_result_always_strict() -> None:
    for name in ["Test", "日本語", "foo@bar.com", "A" * 200]:
        parse_workspace_slug(slugify_workspace_name(name))


# --- generate_unique / conflicts ---


def test_generate_unique_auto_from_name() -> None:
    slug = generate_unique_workspace_slug(name="Acme Corp", occupied=frozenset())
    assert slug.value == "acme-corp"


def test_generate_unique_collision_suffixes() -> None:
    occupied = frozenset({"acme", "acme-2"})
    slug = generate_unique_workspace_slug(name="Acme", occupied=occupied)
    assert slug.value == "acme-3"


def test_generate_unique_suffix_transitions_9_to_10() -> None:
    occupied = frozenset({"ws", *{f"ws-{i}" for i in range(2, 10)}})
    # base "ws" taken; -2..-9 taken → next is -10
    slug = generate_unique_workspace_slug(name="ws", occupied=occupied)
    assert slug.value == "ws-10"


def test_generate_unique_suffix_transitions_99_to_100() -> None:
    occupied = frozenset({"ws", *{f"ws-{i}" for i in range(2, 100)}})
    slug = generate_unique_workspace_slug(name="ws", occupied=occupied)
    assert slug.value == "ws-100"


def test_generate_unique_deterministic_workspace_fallback() -> None:
    slug = generate_unique_workspace_slug(name="!!!", occupied=frozenset())
    assert slug.value == "workspace"
    slug2 = generate_unique_workspace_slug(
        name="!!!", occupied=frozenset({"workspace"})
    )
    assert slug2.value == "workspace-2"


def test_generate_unique_explicit_unchanged() -> None:
    slug = generate_unique_workspace_slug(
        name="Ignored", occupied=frozenset(), explicit="my-slug"
    )
    assert slug.value == "my-slug"


def test_generate_unique_explicit_never_rewritten_on_conflict() -> None:
    with pytest.raises(WorkspaceSlugConflictError):
        generate_unique_workspace_slug(
            name="Ignored",
            occupied=frozenset({"my-slug"}),
            explicit="my-slug",
        )


def test_generate_unique_explicit_invalid_raises() -> None:
    with pytest.raises(WorkspaceIdentityError):
        generate_unique_workspace_slug(
            name="Ignored", occupied=frozenset(), explicit="Bad_Slug"
        )


def test_slug_conflicts_case_fold_against_legacy() -> None:
    assert workspace_slug_conflicts_with_occupied("admin", frozenset({"Admin"}))
    assert workspace_slug_conflicts_with_occupied("Admin", frozenset({"admin"}))
    assert not workspace_slug_conflicts_with_occupied(
        "admin", frozenset({"administrator"})
    )


def test_generate_unique_auto_skips_case_fold_conflict_with_legacy() -> None:
    occupied = frozenset({"Admin"})
    slug = generate_unique_workspace_slug(name="Admin", occupied=occupied)
    assert slug.value == "admin-2"


def test_generate_unique_exhaustion() -> None:
    occupied = frozenset({"ws", *{f"ws-{i}" for i in range(2, 1002)}})
    with pytest.raises(WorkspaceSlugGenerationExhausted):
        generate_unique_workspace_slug(
            name="ws", occupied=occupied, max_attempts=10
        )


# --- reserved ---


def test_reserved_set_is_empty_by_default() -> None:
    assert RESERVED_WORKSPACE_SLUGS_UNDER_W == frozenset()
    assert not is_reserved_workspace_slug("admin")
    assert parse_workspace_slug("admin").value == "admin"


def test_reserved_injected_rejects_explicit_and_skips_auto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import domain.auth.workspace_identity as mod

    monkeypatch.setattr(
        mod, "RESERVED_WORKSPACE_SLUGS_UNDER_W", frozenset({"reserved"})
    )
    assert mod.is_reserved_workspace_slug("reserved")
    with pytest.raises(WorkspaceIdentityError):
        generate_unique_workspace_slug(
            name="x", occupied=frozenset(), explicit="reserved"
        )
    slug = generate_unique_workspace_slug(
        name="reserved", occupied=frozenset()
    )
    assert slug.value != "reserved"
    assert slug.value == "reserved-2"
