"""OpenAPI describes real response and Problem Details contracts."""

import re

from fastapi.testclient import TestClient

from presentation.http.app import create_app

_PROBLEM = "application/problem+json"
_SECRET_PROPERTY = re.compile(r"token|secret|password|(^|_)pat($|_)", re.IGNORECASE)
# path -> (http_method, expected error status codes as strings)
_ERROR_STATUSES: dict[str, tuple[str, tuple[str, ...]]] = {
    "/health": ("get", ("405",)),
    "/api/v1/settings": ("get", ("405", "500")),
    "/api/v1/ollama/status": ("get", ("405", "409", "500")),
    "/api/v1/chat/ask": ("post", ("405", "409", "422", "500", "502")),
    "/api/v1/connectors/google-drive": ("get", ("405", "500")),
    "/api/v1/connectors/google-drive/sync": ("post", ("405", "409", "500", "502")),
    "/api/v1/connectors/google-drive/oauth/start": ("get", ("405", "500")),
    "/api/v1/connectors/google-drive/oauth/callback": ("get", ("405", "500")),
    "/api/v1/connectors/github": ("get", ("405", "500")),
    "/api/v1/connectors/github/last-sync": ("get", ("405", "500")),
    "/api/v1/connectors/github/repos": ("get", ("405", "409", "500", "502")),
    "/api/v1/connectors/github/projects": ("get", ("405", "409", "422", "500", "502")),
    "/api/v1/connectors/github/selection": ("get", ("405", "409", "500")),
    "/api/v1/connectors/github/sync": ("post", ("405", "409", "500", "502")),
    "/api/v1/connectors/github/oauth/start": ("get", ("405", "500")),
    "/api/v1/connectors/github/oauth/callback": ("get", ("405", "500")),
    "/api/v1/test-design/drafts": ("post", ("404", "405", "409", "422", "500", "502")),
}


_DOCUMENTS_ERROR_STATUSES: dict[tuple[str, str], tuple[str, ...]] = {
    ("/api/v1/documents", "get"): ("405", "500"),
    ("/api/v1/documents", "post"): ("405", "409", "413", "422", "500"),
    ("/api/v1/documents/{source_id}/version", "post"): (
        "404",
        "405",
        "409",
        "413",
        "422",
        "500",
    ),
    ("/api/v1/documents/{source_id}", "delete"): ("405", "409", "422", "500"),
    ("/api/v1/documents/{source_id}/content", "get"): (
        "404",
        "405",
        "422",
        "500",
    ),
    ("/api/v1/documents/{source_id}/download", "get"): (
        "404",
        "405",
        "422",
        "500",
    ),
    ("/api/v1/documents/{source_id}/chunks", "get"): ("404", "405", "422", "500"),
}

_JIRA_ERROR_STATUSES: dict[tuple[str, str], tuple[str, ...]] = {
    ("/api/v1/connectors/jira", "get"): ("405", "500"),
    ("/api/v1/connectors/jira", "delete"): ("405", "409", "500"),
    ("/api/v1/connectors/jira/last-sync", "get"): ("405", "500"),
    ("/api/v1/connectors/jira/oauth/start", "get"): ("405", "409", "500"),
    ("/api/v1/connectors/jira/oauth/callback", "get"): ("405", "409", "500"),
    ("/api/v1/connectors/jira/sites", "get"): ("405", "409", "500", "502"),
    ("/api/v1/connectors/jira/site", "put"): ("405", "409", "422", "500", "502"),
    ("/api/v1/connectors/jira/projects", "get"): ("405", "409", "422", "500", "502"),
    ("/api/v1/connectors/jira/selection", "get"): ("405", "409", "500"),
    ("/api/v1/connectors/jira/selection", "put"): ("405", "409", "422", "500", "502"),
    ("/api/v1/connectors/jira/sync", "post"): ("405", "409", "500", "502"),
}


_PROJECT_ERROR_STATUSES: dict[tuple[str, str], tuple[str, ...]] = {
    ("/api/v1/projects", "get"): ("500",),
    ("/api/v1/projects", "post"): ("403", "409", "422", "500"),
    ("/api/v1/projects/{project_id}", "get"): ("404", "422", "500"),
    ("/api/v1/projects/{project_id}/sources", "post"): ("404", "409", "422", "500"),
    ("/api/v1/projects/{project_id}/sources", "delete"): ("404", "409", "422", "500"),
    ("/api/v1/projects/{project_id}/sources/confirm", "post"): (
        "404",
        "409",
        "422",
        "500",
    ),
}


_ADMIN_MCP_ERROR_STATUSES: dict[tuple[str, str], tuple[str, ...]] = {
    ("/api/v1/admin/mcp/server", "get"): ("401", "500"),
    ("/api/v1/admin/mcp/tools", "get"): ("401", "500"),
    ("/api/v1/admin/mcp/profiles", "get"): ("401", "500"),
    ("/api/v1/admin/mcp/profiles", "post"): ("401", "404", "422", "500"),
    ("/api/v1/admin/mcp/profiles/{profile_id}", "get"): ("401", "404", "500"),
    ("/api/v1/admin/mcp/profiles/{profile_id}/allowlist", "put"): (
        "401",
        "404",
        "422",
        "500",
    ),
    ("/api/v1/admin/mcp/profiles/{profile_id}/rotate", "post"): ("401", "404", "500"),
    ("/api/v1/admin/mcp/profiles/{profile_id}/revoke", "post"): ("401", "404", "500"),
}


def test_openapi_project_routes_declare_problem_errors() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()

    for (path, method), statuses in _PROJECT_ERROR_STATUSES.items():
        responses = schema["paths"][path][method]["responses"]
        for status in statuses:
            content = responses[status]["content"]
            assert list(content) == [_PROBLEM], f"{path} {method} {status}"
    project = schema["components"]["schemas"]["ProjectResponse"]["properties"]
    assert "workspace_id" not in project


def test_openapi_workspace_audit_routes_declare_problem_errors() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    path = "/api/v1/workspace/audit/events"
    responses = schema["paths"][path]["get"]["responses"]
    for status in ("401", "403", "500"):
        content = responses[status]["content"]
        assert list(content) == [_PROBLEM], f"{path} get {status}"
    props = schema["components"]["schemas"]["AuditEventResponse"]["properties"]
    assert "payload" not in props
    assert "metadata" not in props
    assert set(props) >= {
        "event_id",
        "actor_user_id",
        "workspace_id",
        "action",
        "resource_kind",
        "resource_id",
        "outcome",
        "occurred_at",
    }


def test_openapi_admin_mcp_routes_declare_problem_errors() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()

    for (path, method), statuses in _ADMIN_MCP_ERROR_STATUSES.items():
        responses = schema["paths"][path][method]["responses"]
        for status in statuses:
            content = responses[status]["content"]
            assert list(content) == [_PROBLEM], f"{path} {method} {status}"
    created = schema["components"]["schemas"]["McpAccessProfileCreatedResponse"][
        "properties"
    ]
    assert "plaintext_token" in created
    profile = schema["components"]["schemas"]["McpAccessProfileResponse"]["properties"]
    assert "plaintext_token" not in profile


def test_openapi_jira_routes_declare_problem_errors() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()

    for (path, method), statuses in _JIRA_ERROR_STATUSES.items():
        responses = schema["paths"][path][method]["responses"]
        for status in statuses:
            content = responses[status]["content"]
            assert list(content) == [_PROBLEM], f"{path} {method} {status}"


def test_openapi_includes_health_and_settings_schemas() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()

    assert "/health" in schema["paths"]
    assert "/api/v1/settings" in schema["paths"]
    assert "/api/v1/capabilities" not in schema["paths"]
    assert "CapabilitiesResponse" not in schema["components"]["schemas"]
    assert "DocumentUploadConstraintsResponse" not in schema["components"]["schemas"]

    health = schema["paths"]["/health"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    settings = schema["paths"]["/api/v1/settings"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]

    components = schema["components"]["schemas"]
    health_name = health.get("$ref", "").rsplit("/", 1)[-1] or "HealthResponse"
    settings_name = (
        settings.get("$ref", "").rsplit("/", 1)[-1] or "RuntimeSettingsResponse"
    )

    assert "status" in components[health_name]["properties"]
    assert set(components[settings_name]["properties"]) >= {
        "providers",
        "default_provider",
        "enabled_packs",
        "constraints",
    }
    document_list = components["DocumentListResponse"]["properties"]
    assert set(document_list) == {"documents"}


def test_openapi_includes_problem_schema() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    components = schema["components"]["schemas"]

    assert "Problem" in components
    props = components["Problem"]["properties"]
    assert {"type", "title", "status", "detail", "code"} <= set(props)


def test_openapi_hub_source_type_is_named_component() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    components = schema["components"]["schemas"]
    assert "HubSourceType" in components
    assert set(components["HubSourceType"]["enum"]) == {
        "knowledge_document",
        "google_drive",
        "github",
        "jira",
    }
    chunks = schema["paths"]["/api/v1/documents/{source_id}/chunks"]["get"]
    source_type = next(
        param
        for param in chunks["parameters"]
        if param["name"] == "source_type"
    )
    assert source_type["schema"] == {"$ref": "#/components/schemas/HubSourceType"}


def test_openapi_error_responses_use_problem_json_only() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()

    for path, (method, statuses) in _ERROR_STATUSES.items():
        responses = schema["paths"][path][method]["responses"]
        for status in statuses:
            content = responses[status]["content"]
            assert list(content) == [_PROBLEM], (
                f"{path} {method} status {status} media types={list(content)}"
            )
            ref = content[_PROBLEM]["schema"].get("$ref", "")
            assert ref.endswith("/Problem"), f"{path} {status} schema ref={ref}"

    for (path, method), statuses in _DOCUMENTS_ERROR_STATUSES.items():
        responses = schema["paths"][path][method]["responses"]
        for status in statuses:
            content = responses[status]["content"]
            assert list(content) == [_PROBLEM], (
                f"{path} {method} status {status} media types={list(content)}"
            )
            ref = content[_PROBLEM]["schema"].get("$ref", "")
            assert ref.endswith("/Problem"), f"{path} {status} schema ref={ref}"


def test_openapi_google_drive_delete_declares_problem_errors() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    delete = schema["paths"]["/api/v1/connectors/google-drive"]["delete"]["responses"]
    assert "204" in delete
    for status in ("405", "409", "500"):
        content = delete[status]["content"]
        assert list(content) == [_PROBLEM]


def test_openapi_documents_delete_does_not_declare_404() -> None:
    """Delete unknown is a 204 no-op — 404 must not appear in the contract."""
    schema = TestClient(create_app()).get("/openapi.json").json()
    delete = schema["paths"]["/api/v1/documents/{source_id}"]["delete"]["responses"]

    assert "404" not in delete
    assert "204" in delete


def test_openapi_does_not_declare_unreachable_error_statuses() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    health = schema["paths"]["/health"]["get"]["responses"]
    settings = schema["paths"]["/api/v1/settings"]["get"]["responses"]

    assert "404" not in health
    assert "422" not in health
    assert "500" not in health
    assert "404" not in settings
    assert "422" not in settings
    assert "502" not in settings


def _is_write_only_secret(prop_schema: object) -> bool:
    if not isinstance(prop_schema, dict):
        return False
    if prop_schema.get("writeOnly") is True or prop_schema.get("format") == "password":
        return True
    return any(
        isinstance(item, dict)
        and (item.get("writeOnly") is True or item.get("format") == "password")
        for item in prop_schema.get("anyOf", [])
    )


def test_openapi_jira_schemas_have_no_token_properties() -> None:
    schema = TestClient(create_app()).get("/openapi.json").json()
    jira_schemas = {
        name: component
        for name, component in schema["components"]["schemas"].items()
        if name.startswith("Jira")
    }

    assert "JiraStatusResponse" in jira_schemas
    for name, component in jira_schemas.items():
        for prop, prop_schema in component.get("properties", {}).items():
            if not _SECRET_PROPERTY.search(prop):
                continue
            # Request-only write-only secrets are intentional (never responses).
            if name.endswith("Request") and _is_write_only_secret(prop_schema):
                continue
            # Boolean capability flags (e.g. pat_connect_available) are not secrets.
            if isinstance(prop_schema, dict) and prop_schema.get("type") == "boolean":
                continue
            raise AssertionError(f"{name}.{prop}")
