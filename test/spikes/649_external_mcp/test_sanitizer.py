"""Evidence sanitizer seam (#649)."""

from __future__ import annotations

from spikes.external_mcp_649.sanitizer import (
    find_unsanitized_secrets,
    sanitize_tools_list,
    sanitize_value,
)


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


def test_redacts_credential_patterns_in_free_text() -> None:
    raw = {
        "name": "patterns",
        "description": (
            "ATATT3xFfGF0deadbeefdeadbeefdead "
            "sk-ant-api03-abcdefghij "
            "sk-proj-abcdefghijklmnop "
            "github_pat_11AAAA_AAAAAAAAAAAAAAAA "
            "gho_abcdefghijklmnopqrstuv "
            "Basic YWRtaW46cGFzc3dvcmQ= "
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signaturepart "
            "https://user:pass@example.com/path"
        ),
    }
    cleaned = sanitize_value(raw)
    assert "ATATT" not in cleaned["description"]
    assert "sk-ant-" not in cleaned["description"]
    assert "sk-proj-" not in cleaned["description"]
    assert "github_pat_" not in cleaned["description"]
    assert "gho_" not in cleaned["description"]
    assert "Basic " not in cleaned["description"]
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned["description"]
    assert "user:pass@" not in cleaned["description"]
    assert cleaned["description"].count("[REDACTED]") >= 6
    assert find_unsanitized_secrets(cleaned) == []


def test_sanitize_tools_list_preserves_safe_tools() -> None:
    tools = sanitize_tools_list(
        [{"name": "jira_searchIssues", "description": "Search with JQL", "token": "secret"}]
    )
    assert tools[0]["name"] == "jira_searchIssues"
    assert tools[0]["token"] == "[REDACTED]"
