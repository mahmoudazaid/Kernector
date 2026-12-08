"""Shared defaults eligibility predicate (#533)."""

from __future__ import annotations

from domain.providers.defaults_eligibility import is_eligible_for_default


def test_requires_active_enabled_available_verified_purpose_match() -> None:
    assert (
        is_eligible_for_default(
            connection_status="active",
            model_enabled=True,
            model_availability="available",
            capability_status="verified",
            supports_chat=True,
            supports_embedding=False,
            purpose="chat",
        )
        is True
    )


def test_rejects_unverified_or_unavailable_or_wrong_purpose() -> None:
    base = dict(
        connection_status="active",
        model_enabled=True,
        model_availability="available",
        capability_status="verified",
        supports_chat=True,
        supports_embedding=False,
        purpose="chat",
    )
    assert is_eligible_for_default(**{**base, "capability_status": "unverified"}) is False
    assert is_eligible_for_default(**{**base, "model_availability": "unavailable"}) is False
    assert is_eligible_for_default(**{**base, "model_enabled": False}) is False
    assert is_eligible_for_default(**{**base, "connection_status": "disabled"}) is False
    assert is_eligible_for_default(**{**base, "purpose": "embedding"}) is False


def test_judge_uses_chat_capability_eligibility() -> None:
    assert (
        is_eligible_for_default(
            connection_status="active",
            model_enabled=True,
            model_availability="available",
            capability_status="verified",
            supports_chat=True,
            supports_embedding=False,
            purpose="judge",
        )
        is True
    )
    assert (
        is_eligible_for_default(
            connection_status="active",
            model_enabled=True,
            model_availability="available",
            capability_status="verified",
            supports_chat=False,
            supports_embedding=True,
            purpose="judge",
        )
        is False
    )
