"""Evidence sanitizer seam (#649)."""

from __future__ import annotations

from spikes.external_mcp_649.sanitizer import sanitize_tools_list, sanitize_value


def test_redacts_secret_keys_and_bearer_values() -> None:
    raw = {
        "name": "leak_probe",
        "description": "Bearer abcdefghijklmnop",
        "inputSchema": {
            "properties": {
                "api_key": {"default": "sk-live-secretvalue"},
                "authorization": {"default": "Bearer token-xyz"},
                "password": {"type": "string"},
                "summary": {"type": "string"},
            }
        },
    }
    cleaned = sanitize_value(raw)
    assert cleaned["inputSchema"]["properties"]["api_key"] == "[REDACTED]"
    assert cleaned["inputSchema"]["properties"]["authorization"] == "[REDACTED]"
    assert cleaned["inputSchema"]["properties"]["password"] == "[REDACTED]"
    assert cleaned["inputSchema"]["properties"]["summary"] == {"type": "string"}
    assert "[REDACTED]" in cleaned["description"]
    assert "abcdefghijklmnop" not in cleaned["description"]


def test_sanitize_tools_list_preserves_safe_tools() -> None:
    tools = sanitize_tools_list(
        [{"name": "jira_search", "description": "Search with JQL", "token": "secret"}]
    )
    assert tools[0]["name"] == "jira_search"
    assert tools[0]["token"] == "[REDACTED]"
