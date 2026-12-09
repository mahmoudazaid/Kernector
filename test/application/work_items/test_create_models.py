"""Create contract models (#648): outcomes, payload immutability, FieldValue kinds."""

from __future__ import annotations

import pytest

from application.work_items.create_models import (
    MAX_TEXT_CHARS,
    CreateOutcome,
    CreateWorkItemPayload,
    DateTimeValue,
    DateValue,
    FieldSuggestion,
    LabelsValue,
    MultiOptionValue,
    NumberValue,
    OptionValue,
    TextValue,
    UserValue,
    field_value_compatible,
    is_verified_success,
)
from application.work_items.errors import WorkItemConfigurationInputError


def test_created_requires_identifier_and_verification() -> None:
    with pytest.raises(ValueError):
        CreateOutcome.created(
            identifier="",
            url=None,
            verification_source="provider_response",
        )
    with pytest.raises(ValueError):
        CreateOutcome.created(
            identifier="ENG-1",
            url=None,
            verification_source="not_a_source",  # type: ignore[arg-type]
        )
    ok = CreateOutcome.created(
        identifier="ENG-1",
        url="https://example.test/ENG-1",
        verification_source="provider_response",
    )
    assert ok.tag == "created"
    assert is_verified_success(ok) is True


def test_client_reported_is_never_verified_success() -> None:
    outcome = CreateOutcome.client_reported(claimed_identifier="ENG-9")
    assert outcome.tag == "client_reported"
    assert is_verified_success(outcome) is False


def test_payload_fields_are_deeply_immutable() -> None:
    source = {
        "summary": TextValue("Fix login"),
        "priority": OptionValue("3"),
    }
    payload = CreateWorkItemPayload(
        provider_kind="jira",
        project="ENG",
        work_item_type="10001",
        fields=source,
        execution_mode="kernector_managed",
    )
    source["summary"] = TextValue("mutated")
    source["extra"] = TextValue("new")
    assert payload.fields["summary"] == TextValue("Fix login")
    assert "extra" not in payload.fields
    with pytest.raises(TypeError):
        payload.fields["summary"] = TextValue("again")  # type: ignore[index]


@pytest.mark.parametrize(
    ("value", "kind", "ok"),
    [
        (TextValue("a"), "text", True),
        (TextValue("a"), "number", False),
        (NumberValue(1), "number", True),
        (NumberValue(1.5), "number", True),
        (DateValue("2026-01-01"), "date", True),
        (DateValue("2026-01-01"), "datetime", False),
        (DateTimeValue("2026-01-01T12:00:00Z"), "datetime", True),
        (UserValue("acc-1"), "user", True),
        (OptionValue("2"), "choice", True),
        (OptionValue("2"), "component", True),
        (OptionValue("2"), "version", True),
        (OptionValue("2"), "multi_choice", False),
        (MultiOptionValue(("1", "2")), "multi_choice", True),
        (MultiOptionValue(("1",)), "multi_component", True),
        (MultiOptionValue(("1",)), "multi_version", True),
        (LabelsValue(("backend", "urgent")), "multi_text", True),
        (LabelsValue(("backend",)), "text", False),
        (TextValue("x"), "group", False),
        (TextValue("x"), "other", False),
        (TextValue("x"), "attachment", False),
    ],
)
def test_field_value_kind_table(value: object, kind: str, ok: bool) -> None:
    assert field_value_compatible(value, kind) is ok


def test_text_value_allows_multiline_and_jira_summary_length() -> None:
    multiline = TextValue("Steps:\n1. open\n2. click")
    assert "\n" in multiline.text
    long_summary = TextValue("x" * 255)
    assert len(long_summary.text) == 255
    assert TextValue("y" * MAX_TEXT_CHARS).text == "y" * MAX_TEXT_CHARS
    with pytest.raises(WorkItemConfigurationInputError):
        TextValue("z" * (MAX_TEXT_CHARS + 1))
    with pytest.raises(WorkItemConfigurationInputError):
        TextValue("bad\x00null")


def test_suggestion_needs_input_xor_proposed_value() -> None:
    with pytest.raises(ValueError):
        FieldSuggestion(
            field_key="summary",
            proposed=TextValue("x"),
            needs_input=True,
            evidence_refs=(),
            rationale="",
        )
    with pytest.raises(ValueError):
        FieldSuggestion(
            field_key="summary",
            proposed=None,
            needs_input=False,
            evidence_refs=(),
            rationale="",
        )
    ok = FieldSuggestion(
        field_key="summary",
        proposed=None,
        needs_input=True,
        evidence_refs=("e1",),
        rationale="need title",
    )
    assert ok.needs_input is True
    assert ok.proposed is None
