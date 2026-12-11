"""Strict UUIDv4 operation-id parsing (ADR 0019 §5)."""

from __future__ import annotations

import uuid

import pytest

from application.progress.operation_ids import parse_operation_id

_VALID = "3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b"


def test_valid_lowercase_v4_is_returned_unchanged() -> None:
    assert parse_operation_id(_VALID) == _VALID


def test_uppercase_v4_is_lowercased() -> None:
    assert parse_operation_id(_VALID.upper()) == _VALID


def test_generated_uuid4_values_are_accepted() -> None:
    for _ in range(20):
        raw = str(uuid.uuid4())
        assert parse_operation_id(raw) == raw


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        " " + _VALID,
        _VALID + " ",
        _VALID.replace("-", ""),
        "3f2b8c1e-9a4d-1e6f-8b2a-1c3d5e7f9a0b",  # version 1
        "3f2b8c1e-9a4d-5e6f-8b2a-1c3d5e7f9a0b",  # version 5
        "3f2b8c1e-9a4d-4e6f-cb2a-1c3d5e7f9a0b",  # variant c
        "3f2b8c1e-9a4d-4e6f-7b2a-1c3d5e7f9a0b",  # variant 7
        "3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0g",  # non-hex
        "{3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b}",
        "urn:uuid:3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b",
        "3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b, 3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b",
        "3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0\u0660",  # non-ASCII digit
        "\uff13f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0",  # fullwidth digit, 36 chars
        "x" * 10_000,
        "00000000-0000-0000-0000-000000000000",
    ],
)
def test_invalid_values_return_none(raw: object) -> None:
    assert parse_operation_id(raw) is None  # type: ignore[arg-type]


def test_non_string_input_returns_none() -> None:
    assert parse_operation_id(12345) is None  # type: ignore[arg-type]
    assert parse_operation_id(b"3f2b8c1e-9a4d-4e6f-8b2a-1c3d5e7f9a0b") is None  # type: ignore[arg-type]


def test_long_input_is_rejected_before_regex(monkeypatch: pytest.MonkeyPatch) -> None:
    import application.progress.operation_ids as ids

    calls: list[str] = []

    class _Spy:
        def fullmatch(self, value: str) -> None:
            calls.append(value)
            return None

    monkeypatch.setattr(ids, "_UUID4_PATTERN", _Spy())
    assert parse_operation_id("a" * 37) is None
    assert parse_operation_id("a" * 35) is None
    assert calls == []
