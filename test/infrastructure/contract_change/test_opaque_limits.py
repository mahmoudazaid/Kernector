"""Opaque comparison stays bounded on mutual and deep ``$ref`` graphs."""

from __future__ import annotations

import json

import pytest

from infrastructure.contract_change import opaque
from infrastructure.contract_change.opaque import opaque_surfaces_differ


def _mutual_spec(*, pattern: str) -> bytes:
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/A"}
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "A": {
                    "type": "object",
                    "properties": {"b": {"$ref": "#/components/schemas/B"}},
                },
                "B": {
                    "type": "object",
                    "properties": {
                        "a": {"$ref": "#/components/schemas/A"},
                        "code": {"type": "string", "pattern": pattern},
                    },
                },
            }
        },
    }
    return json.dumps(document).encode("utf-8")


def test_mutual_refs_with_silent_pattern_change_are_detected() -> None:
    assert (
        opaque_surfaces_differ(_mutual_spec(pattern="^a"), _mutual_spec(pattern="^b"))
        is True
    )


def test_identical_mutual_refs_are_not_a_mismatch() -> None:
    raw = _mutual_spec(pattern="^a")
    assert opaque_surfaces_differ(raw, raw) is False


def test_opaque_visit_limit_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opaque, "_VISIT_LIMIT", 1)
    result = opaque_surfaces_differ(_mutual_spec(pattern="^a"), _mutual_spec(pattern="^b"))
    assert result is None
