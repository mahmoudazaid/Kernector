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


def test_redacts_camel_case_and_hyphen_credential_keys() -> None:
    raw = {
        "apiToken": "hunter2hunter2hunter2",
        "authToken": "abc123abc123abc123",
        "personalAccessToken": "pat-value-should-redact",
        "userPassword": "hunter2hunter2",
        "x-api-key": "header-secret-value",
        "X-Auth-Token": "header-auth-token-value",
        "issueKey": "PROJ-1",
        "nextPageToken": "cursor-not-a-secret",
        "author": "ada",
    }
    cleaned = sanitize_value(raw)
    assert cleaned["apiToken"] == "[REDACTED]"
    assert cleaned["authToken"] == "[REDACTED]"
    assert cleaned["personalAccessToken"] == "[REDACTED]"
    assert cleaned["userPassword"] == "[REDACTED]"
    assert cleaned["x-api-key"] == "[REDACTED]"
    assert cleaned["X-Auth-Token"] == "[REDACTED]"
    assert cleaned["issueKey"] == "PROJ-1"
    assert cleaned["nextPageToken"] == "cursor-not-a-secret"
    assert cleaned["author"] == "ada"


def test_redacts_credential_patterns_in_free_text() -> None:
    fake_jwt = ".".join(["eyJ" + "a" * 20, "eyJ" + "b" * 20, "c" * 20])
    raw = {
        "name": "patterns",
        "description": (
            "ATATT3xFfGF0deadbeefdeadbeefdead "
            "sk-ant-api03-abcdefghij "
            "sk-proj-abcdefghijklmnop "
            "github_pat_11AAAA_AAAAAAAAAAAAAAAA "
            "gho_abcdefghijklmnopqrstuv "
            "Basic YWRtaW46cGFzc3dvcmQxMjM0 "
            f"{fake_jwt} "
            "https://user:pass@example.com/path "
            "Returns basic information about the issue"
        ),
    }
    cleaned = sanitize_value(raw)
    assert "ATATT" not in cleaned["description"]
    assert "sk-ant-" not in cleaned["description"]
    assert "sk-proj-" not in cleaned["description"]
    assert "github_pat_" not in cleaned["description"]
    assert "gho_" not in cleaned["description"]
    assert "Basic YWRtaW46" not in cleaned["description"]
    assert fake_jwt not in cleaned["description"]
    assert "user:pass@" not in cleaned["description"]
    assert "basic information" in cleaned["description"]
    assert cleaned["description"].count("[REDACTED]") >= 6
    assert find_unsanitized_secrets(cleaned) == []


def test_sanitize_tools_list_preserves_safe_tools() -> None:
    tools = sanitize_tools_list(
        [{"name": "jira_searchIssues", "description": "Search with JQL", "token": "secret"}]
    )
    assert tools[0]["name"] == "jira_searchIssues"
    assert tools[0]["token"] == "[REDACTED]"
