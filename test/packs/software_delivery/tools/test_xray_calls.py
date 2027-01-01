"""Xray connector-to-tool error mapping (#199, #397, #769)."""

from __future__ import annotations

import pytest

from domain.errors import ConnectorAuthError, ToolFailureError, ToolSourceNotConnectedError
from packs.software_delivery.tools.xray_calls import call_xray


def test_source_not_connected_propagates() -> None:
    error = ToolSourceNotConnectedError("grant missing")

    def _raise() -> None:
        raise error

    with pytest.raises(ToolSourceNotConnectedError) as caught:
        call_xray(_raise)

    assert caught.value is error


def test_auth_failures_propagate() -> None:
    def _raise() -> None:
        raise ConnectorAuthError("x")

    with pytest.raises(ConnectorAuthError):
        call_xray(_raise)


def test_generic_failures_become_tool_failure() -> None:
    def _raise() -> None:
        raise RuntimeError("x")

    with pytest.raises(ToolFailureError) as caught:
        call_xray(_raise)

    assert str(caught.value) == "Creating Xray tests failed"
