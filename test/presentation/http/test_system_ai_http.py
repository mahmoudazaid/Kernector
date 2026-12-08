"""HTTP provider-first System AI Settings (#465 UX)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_SECRET = "test-openrouter-http-key"


@pytest.fixture
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv(
        "WORKSPACE_CREDENTIAL_MASTER_KEY",
        base64.b64encode(b"\x55" * 32).decode(),
    )
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(username: str, password: str = "secret-password") -> tuple[TestClient, str]:
    client = _client()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return client, response.json()["csrf_token"]


def _admin(auth_env) -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    return _login("admin")


def test_unauthenticated_providers_and_defaults_are_401(auth_env) -> None:
    client = _client()
    assert client.get("/api/v1/system/ai/providers").status_code == 401
    assert client.get("/api/v1/system/ai/defaults").status_code == 401
    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET},
        ).status_code
        == 401
    )


def test_empty_providers_then_openrouter_and_ollama_independent(auth_env) -> None:
    client, csrf = _admin(auth_env)
    empty = client.get("/api/v1/system/ai/providers")
    assert empty.status_code == 200, empty.text
    assert empty.headers.get("cache-control") == "no-store"
    assert empty.json() == []

    missing_csrf = client.put(
        "/api/v1/system/ai/providers/openrouter",
        json={
            "base_url": "https://openrouter.ai/api/v1",
            "request_timeout": 60,
            "api_key": _SECRET,
        },
    )
    assert missing_csrf.status_code == 403
    assert _SECRET not in missing_csrf.text

    openrouter = client.put(
        "/api/v1/system/ai/providers/openrouter",
        json={
            "base_url": "https://openrouter.ai/api/v1",
            "request_timeout": 60,
            "api_key": _SECRET,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert openrouter.status_code == 200, openrouter.text
    card = openrouter.json()
    assert card["provider"] == "openrouter"
    assert card["status"] == "active"
    assert card["credential_status"] == "active"
    assert card["credential_key_hint"] == _SECRET[-4:]
    assert "api_key" not in card
    assert "credential_id" not in card
    assert _SECRET not in openrouter.text

    ollama = client.put(
        "/api/v1/system/ai/providers/ollama",
        json={
            "base_url": "http://localhost:11434",
            "request_timeout": 30,
            "probe_timeout": 5,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert ollama.status_code == 200, ollama.text
    assert ollama.json()["provider"] == "ollama"
    assert "api_key" not in ollama.json()

    listed = client.get("/api/v1/system/ai/providers")
    assert {item["provider"] for item in listed.json()} == {"openrouter", "ollama"}


def test_manual_add_model_post_is_method_not_allowed(auth_env) -> None:
    """Public POST must not create caller-supplied model IDs (#548)."""
    client, csrf = _admin(auth_env)
    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET, "request_timeout": 60},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    response = client.post(
        "/api/v1/system/ai/providers/openrouter/models",
        json={"model_id": "openai/gpt-4o-mini", "display_name": "GPT-4o mini"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 405
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == 405
    assert body["code"] == "http_405"
    assert body["type"] == "https://kernector.dev/problems/http_405"
    assert body["title"] == "HTTP error"
    allow = response.headers.get("allow", "")
    assert "GET" in allow.upper()

    schema = client.get("/openapi.json").json()
    models_path = schema["paths"]["/api/v1/system/ai/providers/{provider}/models"]
    assert "post" not in models_path
    assert "get" in models_path
    assert "AddModelBody" not in schema["components"]["schemas"]


def _catalog_repo():
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )

    settings = get_settings()
    return SqlSystemAiProvidersRepository(
        settings.document_catalog.sql_path,
        crypto=SecretCrypto(
            master_key=settings.credential_vault.master_key,
            key_version=settings.credential_vault.key_version,
        ),
    )


def _enable_model(client: TestClient, csrf: str, provider: str, model_id: str) -> None:
    response = client.patch(
        f"/api/v1/system/ai/providers/{provider}/models/enabled",
        json={"model_id": model_id, "enabled": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text


def test_models_defaults_and_disable_guard(auth_env) -> None:
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.system_ai_providers_contract import (
        _verify_models,
    )

    client, csrf = _admin(auth_env)
    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET, "request_timeout": 60},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    repo = _catalog_repo()
    _verify_models(
        repo,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            ("anthropic/claude-sonnet-4.5", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
    )
    for model_id in (
        "openai/gpt-4o-mini",
        "anthropic/claude-sonnet-4.5",
        "openai/text-embedding-3-small",
    ):
        _enable_model(client, csrf, "openrouter", model_id)

    models = client.get("/api/v1/system/ai/providers/openrouter/models")
    assert models.status_code == 200
    assert len(models.json()) == 3
    embedding_models = [
        item for item in models.json() if item["supports_embedding"]
    ]
    assert len(embedding_models) == 1
    assert embedding_models[0]["model_id"] == "openai/text-embedding-3-small"
    eligible = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible",
        params={"purpose": "chat"},
    )
    assert eligible.status_code == 200
    assert {item["model_id"] for item in eligible.json()} == {
        "openai/gpt-4o-mini",
        "anthropic/claude-sonnet-4.5",
    }
    judge_eligible = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible",
        params={"purpose": "judge"},
    )
    assert judge_eligible.status_code == 200
    assert {item["model_id"] for item in judge_eligible.json()} == {
        "openai/gpt-4o-mini",
        "anthropic/claude-sonnet-4.5",
    }

    # Chat-only model cannot be selected as embedding default even if bypassed.
    bad_embed_default = client.put(
        "/api/v1/system/ai/defaults",
        json={
            "chat_provider": "openrouter",
            "chat_model": "openai/gpt-4o-mini",
            "embedding_provider": "openrouter",
            "embedding_model": "anthropic/claude-sonnet-4.5",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_embed_default.status_code == 422
    assert "embedding" in bad_embed_default.json()["detail"].lower()

    saved = client.put(
        "/api/v1/system/ai/defaults",
        json={
            "chat_provider": "openrouter",
            "chat_model": "openai/gpt-4o-mini",
            "embedding_provider": "openrouter",
            "embedding_model": "openai/text-embedding-3-small",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["rewrite_note"].startswith("Uses the Chat")
    assert "Judge" in saved.json()["judge_note"]
    assert saved.json()["judge_provider"] is None
    assert saved.json()["judge_model"] is None
    assert saved.json()["embedding_provider"] == "openrouter"
    assert saved.json()["embedding_model"] == "openai/text-embedding-3-small"

    # Atomic replace of the single embedding default.
    replaced = client.put(
        "/api/v1/system/ai/defaults",
        json={
            "chat_provider": "openrouter",
            "chat_model": "openai/gpt-4o-mini",
            "embedding_provider": "openrouter",
            "embedding_model": "openai/text-embedding-3-small",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert replaced.status_code == 200, replaced.text
    current = client.get("/api/v1/system/ai/defaults")
    assert current.json()["embedding_model"] == "openai/text-embedding-3-small"

    blocked = client.post(
        "/api/v1/system/ai/providers/openrouter/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 409
    assert "defaults" in blocked.json()["detail"].lower()
    assert _SECRET not in blocked.text

    remove_blocked = client.post(
        "/api/v1/system/ai/providers/openrouter/models/remove",
        json={"model_id": "openai/text-embedding-3-small"},
        headers={"X-CSRF-Token": csrf},
    )
    assert remove_blocked.status_code == 409
    assert "defaults" in remove_blocked.json()["detail"].lower()

    clear = client.put(
        "/api/v1/system/ai/defaults",
        json={
            "chat_provider": None,
            "chat_model": None,
            "embedding_provider": None,
            "embedding_model": None,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert clear.status_code == 200, clear.text
    disabled = client.post(
        "/api/v1/system/ai/providers/openrouter/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["status"] == "disabled"

    enabled = client.post(
        "/api/v1/system/ai/providers/openrouter/enable",
        headers={"X-CSRF-Token": csrf},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["status"] == "active"
    assert enabled.json()["credential_status"] == "active"


def test_defaults_judge_put_omit_clear_and_validation(auth_env) -> None:
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.system_ai_providers_contract import (
        _verify_models,
    )

    client, csrf = _admin(auth_env)
    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET, "request_timeout": 60},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    repo = _catalog_repo()
    _verify_models(
        repo,
        "openrouter",
        [
            ("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
    )
    for model_id in ("openai/gpt-4o-mini", "openai/text-embedding-3-small"):
        _enable_model(client, csrf, "openrouter", model_id)

    base = {
        "chat_provider": "openrouter",
        "chat_model": "openai/gpt-4o-mini",
        "embedding_provider": "openrouter",
        "embedding_model": "openai/text-embedding-3-small",
    }
    set_judge = client.put(
        "/api/v1/system/ai/defaults",
        json={
            **base,
            "judge_provider": "openrouter",
            "judge_model": "openai/gpt-4o-mini",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert set_judge.status_code == 200, set_judge.text
    assert set_judge.json()["judge_provider"] == "openrouter"
    assert set_judge.json()["judge_model"] == "openai/gpt-4o-mini"

    omit = client.put(
        "/api/v1/system/ai/defaults",
        json={
            **base,
            "chat_model": "openai/gpt-4o-mini",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert omit.status_code == 200, omit.text
    assert omit.json()["judge_provider"] == "openrouter"
    assert omit.json()["judge_model"] == "openai/gpt-4o-mini"

    one_key = client.put(
        "/api/v1/system/ai/defaults",
        json={**base, "judge_provider": "openrouter"},
        headers={"X-CSRF-Token": csrf},
    )
    assert one_key.status_code == 422
    mixed = client.put(
        "/api/v1/system/ai/defaults",
        json={**base, "judge_provider": "openrouter", "judge_model": None},
        headers={"X-CSRF-Token": csrf},
    )
    assert mixed.status_code == 422
    ineligible = client.put(
        "/api/v1/system/ai/defaults",
        json={
            **base,
            "judge_provider": "openrouter",
            "judge_model": "openai/text-embedding-3-small",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert ineligible.status_code == 422
    assert client.get("/api/v1/system/ai/defaults").json()["judge_model"] == (
        "openai/gpt-4o-mini"
    )

    cleared = client.put(
        "/api/v1/system/ai/defaults",
        json={**base, "judge_provider": None, "judge_model": None},
        headers={"X-CSRF-Token": csrf},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["judge_provider"] is None
    assert cleared.json()["judge_model"] is None
    assert cleared.json()["chat_model"] == "openai/gpt-4o-mini"


def test_ollama_catalog_refresh_is_supported(auth_env, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_ollama_connect(monkeypatch)
    client, csrf = _admin(auth_env)
    created = client.put(
        "/api/v1/system/ai/providers/ollama",
        json={"base_url": "http://localhost:11434", "request_timeout": 30},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 200, created.text
    refreshed = client.post(
        "/api/v1/system/ai/providers/ollama/models/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert refreshed.status_code == 200, refreshed.text
    body = refreshed.json()
    assert body["catalog_refresh_health"] == "ok"
    assert "models_discovery_status" not in body
    assert body["allowed_model_count"] == 1
    assert "temporarily unavailable" not in refreshed.text


@pytest.mark.parametrize("role", ["workspace_admin", "member", "viewer"])
def test_workspace_roles_denied_even_with_csrf(auth_env, role: str) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user(role, "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role=role)
    client, csrf = _login(role)
    assert client.get("/api/v1/system/ai/providers").status_code == 403
    put = client.put(
        "/api/v1/system/ai/providers/openrouter",
        json={"api_key": _SECRET, "request_timeout": 60},
        headers={"X-CSRF-Token": csrf},
    )
    assert put.status_code == 403
    assert _SECRET not in put.text


def test_openapi_marks_openrouter_key_write_only(auth_env) -> None:
    schema = _client().get("/openapi.json").json()
    request = schema["components"]["schemas"]["OpenRouterProviderBody"]
    assert "api_key" in request["properties"]
    key_schema = request["properties"]["api_key"]
    assert (
        key_schema.get("writeOnly") is True
        or key_schema.get("format") == "password"
        or any(
            isinstance(item, dict)
            and (item.get("writeOnly") is True or item.get("format") == "password")
            for item in key_schema.get("anyOf", [])
        )
    )
    assert "api_key" not in schema["components"]["schemas"]["ProviderCardResponse"][
        "properties"
    ]
    assert "OllamaProviderBody" in schema["components"]["schemas"]
    assert "api_key" not in schema["components"]["schemas"]["OllamaProviderBody"][
        "properties"
    ]
    models_path = schema["paths"]["/api/v1/system/ai/providers/{provider}/models"]
    assert "post" not in models_path
    assert "get" in models_path
    assert "AddModelBody" not in schema["components"]["schemas"]
    model_response = schema["components"]["schemas"]["ProviderModelResponse"]
    assert "capability_status" in model_response["properties"]
    assert "supports_chat" in model_response["properties"]
    assert "supports_embedding" in model_response["properties"]

def _patch_openrouter_connect(
    monkeypatch: pytest.MonkeyPatch,
    *,
    catalog_mode: str = "ok",
) -> list[str]:
    """Deterministic OpenRouter connect: detector + catalog fixtures, no live HTTP."""
    import json

    import httpx

    from composition.providers.catalog_registry import CatalogAdapterRegistry
    from infrastructure.providers.openrouter_model_catalog import OpenRouterModelCatalog
    import composition.providers.catalog_wiring as catalog_wiring
    import infrastructure.llm.ai_connection_probes as probes

    refresh_calls: list[str] = []

    class _Detector:
        def detect(self, *, base_url: str, api_key: str | None) -> str | None:
            assert api_key == _SECRET or api_key is None or isinstance(api_key, str)
            return "openrouter"

    def _dispatch(request: httpx.Request) -> httpx.Response:
        if catalog_mode == "unavailable":
            return httpx.Response(503, text="unavailable")
        path = request.url.path
        query = str(request.url.query)
        if path.endswith("/models") and "output_modalities=text" in query:
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(
                    {
                        "data": [
                            {"id": "openai/gpt-4o", "name": "GPT-4o"},
                            {"id": "anthropic/claude-haiku-4.5", "name": "Haiku"},
                        ]
                    }
                ).encode(),
            )
        if path.endswith("/embeddings/models"):
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(
                    {
                        "data": [
                            {
                                "id": "openai/text-embedding-3-small",
                                "name": "embed-small",
                            }
                        ]
                    }
                ).encode(),
            )
        return httpx.Response(404, text="missing")

    catalog = OpenRouterModelCatalog(transport=httpx.MockTransport(_dispatch))

    def _registry() -> CatalogAdapterRegistry:
        return CatalogAdapterRegistry({"openrouter": catalog})

    original_build = catalog_wiring.build_refresh_provider_model_catalog

    def _build_refresh(settings):  # noqa: ANN001
        use_case = original_build(settings)
        # Wrap execute to count invocations while keeping real persistence.
        inner = use_case.execute

        def execute(provider_id: str):
            refresh_calls.append(provider_id)
            return inner(provider_id)

        use_case.execute = execute  # type: ignore[method-assign]
        return use_case

    monkeypatch.setattr(probes, "AiConnectionDetector", _Detector)
    monkeypatch.setattr(catalog_wiring, "build_catalog_adapter_registry", _registry)
    monkeypatch.setattr(
        catalog_wiring, "build_refresh_provider_model_catalog", _build_refresh
    )
    return refresh_calls


def _patch_ollama_connect(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Deterministic Ollama connect via catalog adapter (no legacy discoverer)."""
    from composition.providers.catalog_registry import CatalogAdapterRegistry
    from infrastructure.providers.ollama_model_catalog import OllamaModelCatalog
    import composition.providers.catalog_wiring as catalog_wiring
    import infrastructure.llm.ai_connection_probes as probes

    refresh_calls: list[str] = []

    class _Detector:
        def detect(self, *, base_url: str, api_key: str | None) -> str | None:
            return "ollama"

    class _TagsResp:
        status_code = 200
        headers: dict[str, str] = {}
        text = ""

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"models": [{"name": "llama3.2"}]}

    class _ShowResp:
        status_code = 200
        headers: dict[str, str] = {}
        text = ""

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"capabilities": ["completion"]}

    def _http_get(url: str, **kwargs):  # noqa: ANN001
        _ = kwargs
        assert url.rstrip("/").endswith("/api/tags")
        return _TagsResp()

    def _http_post(url: str, **kwargs):  # noqa: ANN001
        _ = kwargs
        assert url.rstrip("/").endswith("/api/show")
        return _ShowResp()

    catalog = OllamaModelCatalog(
        http_get=_http_get, http_post=_http_post, timeout=1.0
    )

    def _registry() -> CatalogAdapterRegistry:
        return CatalogAdapterRegistry({"ollama": catalog})

    original_build = catalog_wiring.build_refresh_provider_model_catalog

    def _build_refresh(settings):  # noqa: ANN001
        use_case = original_build(settings)
        inner = use_case.execute

        def execute(provider_id: str):
            refresh_calls.append(provider_id)
            return inner(provider_id)

        use_case.execute = execute  # type: ignore[method-assign]
        return use_case

    monkeypatch.setattr(probes, "AiConnectionDetector", _Detector)
    monkeypatch.setattr(catalog_wiring, "build_catalog_adapter_registry", _registry)
    monkeypatch.setattr(
        catalog_wiring, "build_refresh_provider_model_catalog", _build_refresh
    )
    return refresh_calls


def test_connect_detects_openrouter_without_leaking_secret(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh_calls = _patch_openrouter_connect(monkeypatch)

    client, csrf = _admin(auth_env)
    response = client.post(
        "/api/v1/system/ai/providers/connections",
        json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["catalog_refresh_health"] == "ok"
    assert body["catalog_refresh_succeeded_at"]
    assert body["allowed_model_count"] == 0  # discovered rows stay disabled
    assert refresh_calls == ["openrouter"]
    assert _SECRET not in response.text
    assert "api_key" not in body
    models = client.get("/api/v1/system/ai/providers/openrouter/models")
    assert models.status_code == 200
    by_id = {m["model_id"]: m for m in models.json()}
    assert by_id["openai/gpt-4o"]["capability_status"] == "verified"
    assert by_id["openai/gpt-4o"]["supports_chat"] is True
    assert by_id["openai/gpt-4o"]["enabled"] is False
    assert by_id["openai/text-embedding-3-small"]["supports_embedding"] is True
    assert by_id["openai/text-embedding-3-small"]["enabled"] is False
    eligible_chat = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=chat"
    )
    assert eligible_chat.json() == []


def test_update_openrouter_reuses_stored_api_key_when_omitted(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh_calls = _patch_openrouter_connect(monkeypatch)
    client, csrf = _admin(auth_env)
    created = client.post(
        "/api/v1/system/ai/providers/connections",
        json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 200, created.text
    assert refresh_calls == ["openrouter"]

    updated = client.put(
        "/api/v1/system/ai/providers/openrouter/connection",
        json={"base_url": "https://openrouter.ai/api/v1"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["provider"] == "openrouter"
    assert body["credential_status"] == "active"
    assert body["credential_key_hint"]
    assert _SECRET not in updated.text
    assert refresh_calls == ["openrouter", "openrouter"]


def test_connect_openrouter_refresh_failure_keeps_connection(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh_calls = _patch_openrouter_connect(
        monkeypatch, catalog_mode="unavailable"
    )
    client, csrf = _admin(auth_env)
    response = client.post(
        "/api/v1/system/ai/providers/connections",
        json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["catalog_refresh_health"] == "unavailable"
    assert body["catalog_refresh_attempted_at"]
    assert body.get("catalog_refresh_succeeded_at") in (None, "")
    assert refresh_calls == ["openrouter"]
    listed = client.get("/api/v1/system/ai/providers")
    assert any(item["provider"] == "openrouter" for item in listed.json())


def test_update_openrouter_verifies_existing_enabled_models_for_defaults(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from domain.providers.model_capabilities import ModelCapability
    from test.infrastructure.providers.system_ai_providers_contract import (
        _verify_models,
    )

    refresh_calls = _patch_openrouter_connect(monkeypatch)
    client, csrf = _admin(auth_env)

    assert (
        client.put(
            "/api/v1/system/ai/providers/openrouter",
            json={"api_key": _SECRET, "base_url": "https://openrouter.ai/api/v1"},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    _verify_models(
        _catalog_repo(),
        "openrouter",
        [
            ("openai/gpt-4o", frozenset({ModelCapability.CHAT})),
            (
                "openai/text-embedding-3-small",
                frozenset({ModelCapability.EMBEDDING}),
            ),
        ],
    )
    _enable_model(client, csrf, "openrouter", "openai/gpt-4o")
    _enable_model(
        client, csrf, "openrouter", "openai/text-embedding-3-small"
    )

    updated = client.put(
        "/api/v1/system/ai/providers/openrouter/connection",
        json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["catalog_refresh_health"] == "ok"
    assert refresh_calls == ["openrouter"]

    models = {
        m["model_id"]: m
        for m in client.get("/api/v1/system/ai/providers/openrouter/models").json()
    }
    assert models["openai/gpt-4o"]["enabled"] is True
    assert models["openai/gpt-4o"]["capability_status"] == "verified"
    assert models["openai/gpt-4o"]["supports_chat"] is True
    assert models["openai/text-embedding-3-small"]["enabled"] is True
    assert models["openai/text-embedding-3-small"]["capability_status"] == "verified"
    assert models["openai/text-embedding-3-small"]["supports_embedding"] is True
    # Newly discovered catalog row stays disabled / excluded from defaults.
    assert models["anthropic/claude-haiku-4.5"]["enabled"] is False
    assert models["anthropic/claude-haiku-4.5"]["capability_status"] == "verified"

    chat_eligible = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=chat"
    ).json()
    embed_eligible = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=embedding"
    ).json()
    assert {m["model_id"] for m in chat_eligible} == {"openai/gpt-4o"}
    assert {m["model_id"] for m in embed_eligible} == {
        "openai/text-embedding-3-small"
    }
    assert "anthropic/claude-haiku-4.5" not in {
        m["model_id"] for m in chat_eligible
    }


def test_refresh_preserves_last_known_good_on_failure(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh_calls = _patch_openrouter_connect(monkeypatch)
    client, csrf = _admin(auth_env)
    assert (
        client.post(
            "/api/v1/system/ai/providers/connections",
            json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    _enable_model(client, csrf, "openrouter", "openai/gpt-4o")
    before = {
        m["model_id"]: m
        for m in client.get("/api/v1/system/ai/providers/openrouter/models").json()
    }
    assert before["openai/gpt-4o"]["capability_status"] == "verified"
    assert before["openai/gpt-4o"]["supports_chat"] is True
    assert before["openai/gpt-4o"]["enabled"] is True

    # Flip catalog fixture to unavailable and refresh again.
    _patch_openrouter_connect(monkeypatch, catalog_mode="unavailable")
    failed = client.post(
        "/api/v1/system/ai/providers/openrouter/models/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["catalog_refresh_health"] == "unavailable"
    after = {
        m["model_id"]: m
        for m in client.get("/api/v1/system/ai/providers/openrouter/models").json()
    }
    assert after["openai/gpt-4o"]["capability_status"] == "verified"
    assert after["openai/gpt-4o"]["supports_chat"] is True
    assert after["openai/gpt-4o"]["enabled"] is True
    eligible = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=chat"
    ).json()
    assert {m["model_id"] for m in eligible} == {"openai/gpt-4o"}
    assert _SECRET not in failed.text
    assert len(refresh_calls) >= 1


def test_ollama_connect_uses_ollama_catalog_refresh(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh_calls = _patch_ollama_connect(monkeypatch)

    client, csrf = _admin(auth_env)
    response = client.post(
        "/api/v1/system/ai/providers/connections",
        json={"base_url": "http://localhost:11434"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    assert response.json()["provider"] == "ollama"
    assert response.json()["allowed_model_count"] == 1
    assert response.json()["catalog_refresh_health"] == "ok"
    assert refresh_calls == ["ollama"]


def test_connect_ollama_without_key(auth_env, monkeypatch: pytest.MonkeyPatch) -> None:
    refresh_calls = _patch_ollama_connect(monkeypatch)

    client, csrf = _admin(auth_env)
    response = client.post(
        "/api/v1/system/ai/providers/connections",
        json={"base_url": "http://localhost:11434"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    assert response.json()["provider"] == "ollama"
    assert response.json()["allowed_model_count"] == 1
    assert refresh_calls == ["ollama"]


def test_connect_unsupported_service_is_sanitized(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Detector:
        def detect(self, *, base_url: str, api_key: str | None) -> str | None:
            return None

    import infrastructure.llm.ai_connection_probes as probes

    monkeypatch.setattr(probes, "AiConnectionDetector", _Detector)

    client, csrf = _admin(auth_env)
    response = client.post(
        "/api/v1/system/ai/providers/connections",
        json={
            "base_url": "https://example.com/v1",
            "api_key": _SECRET,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Unsupported AI service"
    assert _SECRET not in response.text
    listed = client.get("/api/v1/system/ai/providers")
    assert listed.json() == []


def test_models_rediscover_route_is_removed(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hard-remove: rediscover returns 404 and is absent from OpenAPI (#553)."""
    refresh_calls = _patch_openrouter_connect(monkeypatch)
    client, csrf = _admin(auth_env)
    assert (
        client.post(
            "/api/v1/system/ai/providers/connections",
            json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    refresh_calls.clear()

    rediscovered = client.post(
        "/api/v1/system/ai/providers/openrouter/models/rediscover",
        headers={"X-CSRF-Token": csrf},
    )
    assert rediscovered.status_code == 404, rediscovered.text
    assert rediscovered.status_code != 410

    openapi_paths = client.app.openapi()["paths"]
    assert "/api/v1/system/ai/providers/{provider}/models/rediscover" not in openapi_paths

    refreshed = client.post(
        "/api/v1/system/ai/providers/openrouter/models/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refresh_calls == ["openrouter"]
    assert refreshed.json()["catalog_refresh_health"] == "ok"


def test_set_model_enabled_allowlists_slash_ids_and_gates_eligible(
    auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_openrouter_connect(monkeypatch)
    client, csrf = _admin(auth_env)
    assert (
        client.post(
            "/api/v1/system/ai/providers/connections",
            json={"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )

    listed = client.get("/api/v1/system/ai/providers/openrouter/models")
    assert listed.status_code == 200
    by_id = {m["model_id"]: m for m in listed.json()}
    assert "openai/text-embedding-3-small" in by_id
    assert by_id["openai/text-embedding-3-small"]["enabled"] is False
    assert by_id["openai/text-embedding-3-small"]["capability_status"] == "verified"
    assert by_id["openai/gpt-4o"]["enabled"] is False
    # Diagnostics include both enabled and disabled rows.
    assert any(not m["enabled"] for m in listed.json())

    assert (
        client.get(
            "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=embedding"
        ).json()
        == []
    )

    enabled = client.patch(
        "/api/v1/system/ai/providers/openrouter/models/enabled",
        json={"model_id": "openai/text-embedding-3-small", "enabled": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert enabled.status_code == 200, enabled.text
    body = enabled.json()
    assert body["model_id"] == "openai/text-embedding-3-small"
    assert body["enabled"] is True
    assert body["supports_embedding"] is True
    assert body["capability_status"] == "verified"
    assert body["capability_source"]
    assert body["verified_at"]

    eligible = client.get(
        "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=embedding"
    ).json()
    assert {m["model_id"] for m in eligible} == {"openai/text-embedding-3-small"}

    card = client.get("/api/v1/system/ai/providers").json()
    openrouter = next(c for c in card if c["provider"] == "openrouter")
    assert openrouter["allowed_model_count"] == 1

    # Bind as embedding default, then disabling must conflict and stay enabled.
    assert (
        client.put(
            "/api/v1/system/ai/defaults",
            json={
                "chat_provider": None,
                "chat_model": None,
                "embedding_provider": "openrouter",
                "embedding_model": "openai/text-embedding-3-small",
            },
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    blocked = client.patch(
        "/api/v1/system/ai/providers/openrouter/models/enabled",
        json={"model_id": "openai/text-embedding-3-small", "enabled": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 409
    assert "defaults" in blocked.json()["detail"].lower()
    still = {
        m["model_id"]: m
        for m in client.get(
            "/api/v1/system/ai/providers/openrouter/models"
        ).json()
    }
    assert still["openai/text-embedding-3-small"]["enabled"] is True

    assert (
        client.put(
            "/api/v1/system/ai/defaults",
            json={
                "chat_provider": None,
                "chat_model": None,
                "embedding_provider": None,
                "embedding_model": None,
            },
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )
    disabled = client.patch(
        "/api/v1/system/ai/providers/openrouter/models/enabled",
        json={"model_id": "openai/text-embedding-3-small", "enabled": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["enabled"] is False
    assert disabled.json()["capability_status"] == "verified"
    assert disabled.json()["supports_embedding"] is True
    assert (
        client.get(
            "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=embedding"
        ).json()
        == []
    )
    after = {
        m["model_id"]: m
        for m in client.get(
            "/api/v1/system/ai/providers/openrouter/models"
        ).json()
    }
    assert "openai/text-embedding-3-small" in after

    # Re-enable without another catalog refresh.
    again = client.patch(
        "/api/v1/system/ai/providers/openrouter/models/enabled",
        json={"model_id": "openai/text-embedding-3-small", "enabled": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert again.status_code == 200
    assert again.json()["enabled"] is True
    assert {
        m["model_id"]
        for m in client.get(
            "/api/v1/system/ai/providers/openrouter/models/eligible?purpose=embedding"
        ).json()
    } == {"openai/text-embedding-3-small"}

    schema = client.get("/openapi.json").json()
    assert (
        "/api/v1/system/ai/providers/{provider}/models/enabled"
        in schema["paths"]
    )
    enabled_body = schema["components"]["schemas"]["SetModelEnabledBody"]
    assert "model_id" in enabled_body["properties"]
    assert "enabled" in enabled_body["properties"]
    assert "supports_chat" not in enabled_body["properties"]

