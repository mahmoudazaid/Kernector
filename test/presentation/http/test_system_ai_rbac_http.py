"""HTTP RBAC contract for System AI Settings (#36).

Seam: every ``/api/v1/system/ai/*`` route requires authentication and
``system.settings.manage``. Allowed-permission paths stub the downstream
collaborator and assert an exact status plus invocation.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_SECRET = "rbac-matrix-secret-key"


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


def _user_with_manage(auth_env) -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    user = store.create_user("sysmgr", "secret-password")
    store.grant_system_admin(user.user_id)
    return _login("sysmgr")


def _user_without_manage(auth_env) -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    store.create_user("plain", "secret-password")
    return _login("plain")


_FAKE_CARD = ProviderCardView(
    provider="openrouter",
    display_name="OpenRouter",
    status="active",
    base_url="https://openrouter.ai/api/v1",
    request_timeout=60.0,
    probe_timeout=None,
    credential_key_hint="cret",
    credential_status="active",
    available_model_count=1,
    allowed_model_count=1,
    supports_embeddings=True,
)

_FAKE_MODEL = ProviderModelView(
    provider="openrouter",
    model_id="vendor/chat-a",
    display_name="Chat A",
    via_label="OpenRouter",
    supports_chat=True,
    supports_embedding=False,
    capability_status="verified",
    enabled=True,
    updated_at="2026-01-01T00:00:00+00:00",
)

_FAKE_DEFAULTS = SystemAiDefaults(
    chat_provider="openrouter",
    chat_model="vendor/chat-a",
    embedding_provider=None,
    embedding_model=None,
)


@dataclass(frozen=True, slots=True)
class _Route:
    name: str
    method: str
    path: str
    json: dict[str, Any] | None
    needs_csrf: bool
    stub: Callable[[pytest.MonkeyPatch], MagicMock] | None
    allowed_status: int


def _stub_repo_reads(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    repo = MagicMock()
    repo.list_provider_cards.return_value = (_FAKE_CARD,)
    repo.list_models.return_value = (_FAKE_MODEL,)
    repo.list_eligible_default_models.return_value = (_FAKE_MODEL,)
    repo.get_defaults.return_value = _FAKE_DEFAULTS
    monkeypatch.setattr(
        "presentation.http.routes.system_ai._repo", lambda: repo
    )
    return repo


def _stub_use_case(
    monkeypatch: pytest.MonkeyPatch,
    *,
    module: str,
    class_name: str,
    result: Any,
) -> MagicMock:
    calls = MagicMock()

    class _Stub:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def execute(self, *args: Any, **kwargs: Any) -> Any:
            calls(*args, **kwargs)
            return result

    monkeypatch.setattr(f"{module}.{class_name}", _Stub)
    return calls


def _stub_builder(
    monkeypatch: pytest.MonkeyPatch,
    *,
    module: str,
    name: str,
    result: Any,
) -> MagicMock:
    calls = MagicMock()

    class _UseCase:
        def execute(self, *args: Any, **kwargs: Any) -> Any:
            calls(*args, **kwargs)
            return result

    monkeypatch.setattr(f"{module}.{name}", lambda *a, **k: _UseCase())
    return calls


def _stub_connect_create(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    from application.providers.detect_ai_connection import DetectAiConnectionResult

    return _stub_builder(
        monkeypatch,
        module="composition.providers.ai_connection_wiring",
        name="build_detect_and_create_ai_connection",
        result=DetectAiConnectionResult(card=_FAKE_CARD),
    )


def _stub_connect_update(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    from application.providers.detect_ai_connection import DetectAiConnectionResult

    return _stub_builder(
        monkeypatch,
        module="composition.providers.ai_connection_wiring",
        name="build_detect_and_update_ai_connection",
        result=DetectAiConnectionResult(card=_FAKE_CARD),
    )


def _stub_rediscover(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    from application.providers.detect_ai_connection import DetectAiConnectionResult

    return _stub_builder(
        monkeypatch,
        module="composition.providers.ai_connection_wiring",
        name="build_rediscover_provider_models",
        result=DetectAiConnectionResult(card=_FAKE_CARD),
    )


def _stub_refresh(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    from application.providers.refresh_provider_model_catalog import (
        RefreshProviderModelCatalogResult,
    )

    return _stub_builder(
        monkeypatch,
        module="composition.providers.catalog_wiring",
        name="build_refresh_provider_model_catalog",
        result=RefreshProviderModelCatalogResult(
            card=_FAKE_CARD, defaults=_FAKE_DEFAULTS, model_count=1
        ),
    )


def _stub_upsert_openrouter(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="UpsertOpenRouterProvider",
        result=_FAKE_CARD,
    )


def _stub_upsert_ollama(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    ollama_card = ProviderCardView(
        provider="ollama",
        display_name="Ollama",
        status="active",
        base_url="http://localhost:11434",
        request_timeout=30.0,
        probe_timeout=5.0,
        credential_key_hint=None,
        credential_status=None,
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=True,
    )
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="UpsertOllamaProvider",
        result=ollama_card,
    )


def _stub_rotate(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="RotateSystemAiProviderKey",
        result=_FAKE_CARD,
    )


def _stub_disable(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="DisableSystemAiProvider",
        result=_FAKE_CARD,
    )


def _stub_enable(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="EnableSystemAiProvider",
        result=_FAKE_CARD,
    )


def _stub_add_model(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="AddProviderModel",
        result=_FAKE_MODEL,
    )


def _stub_set_enabled(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="SetProviderModelEnabled",
        result=_FAKE_MODEL,
    )


def _stub_remove_model(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="RemoveProviderModel",
        result=None,
    )


def _stub_save_defaults(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    return _stub_use_case(
        monkeypatch,
        module="application.providers.system_ai_providers",
        class_name="SaveSystemAiDefaults",
        result=_FAKE_DEFAULTS,
    )


_ROUTES: tuple[_Route, ...] = (
    _Route(
        "list_providers",
        "GET",
        "/api/v1/system/ai/providers",
        None,
        False,
        _stub_repo_reads,
        200,
    ),
    _Route(
        "list_models",
        "GET",
        "/api/v1/system/ai/providers/openrouter/models",
        None,
        False,
        _stub_repo_reads,
        200,
    ),
    _Route(
        "list_eligible",
        "GET",
        "/api/v1/system/ai/providers/openrouter/models/eligible",
        None,
        False,
        _stub_repo_reads,
        200,
    ),
    _Route(
        "get_defaults",
        "GET",
        "/api/v1/system/ai/defaults",
        None,
        False,
        _stub_repo_reads,
        200,
    ),
    _Route(
        "connect",
        "POST",
        "/api/v1/system/ai/providers/connections",
        {"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
        True,
        _stub_connect_create,
        200,
    ),
    _Route(
        "update_connection",
        "PUT",
        "/api/v1/system/ai/providers/openrouter/connection",
        {"base_url": "https://openrouter.ai/api/v1", "api_key": _SECRET},
        True,
        _stub_connect_update,
        200,
    ),
    _Route(
        "rediscover",
        "POST",
        "/api/v1/system/ai/providers/openrouter/models/rediscover",
        None,
        True,
        _stub_rediscover,
        200,
    ),
    _Route(
        "put_openrouter",
        "PUT",
        "/api/v1/system/ai/providers/openrouter",
        {
            "base_url": "https://openrouter.ai/api/v1",
            "request_timeout": 60,
            "api_key": _SECRET,
        },
        True,
        _stub_upsert_openrouter,
        200,
    ),
    _Route(
        "put_ollama",
        "PUT",
        "/api/v1/system/ai/providers/ollama",
        {
            "base_url": "http://localhost:11434",
            "request_timeout": 30,
            "probe_timeout": 5,
        },
        True,
        _stub_upsert_ollama,
        200,
    ),
    _Route(
        "rotate",
        "POST",
        "/api/v1/system/ai/providers/openrouter/rotate",
        {"api_key": _SECRET},
        True,
        _stub_rotate,
        200,
    ),
    _Route(
        "disable",
        "POST",
        "/api/v1/system/ai/providers/openrouter/disable",
        None,
        True,
        _stub_disable,
        200,
    ),
    _Route(
        "enable",
        "POST",
        "/api/v1/system/ai/providers/openrouter/enable",
        None,
        True,
        _stub_enable,
        200,
    ),
    _Route(
        "refresh",
        "POST",
        "/api/v1/system/ai/providers/openrouter/models/refresh",
        None,
        True,
        _stub_refresh,
        200,
    ),
    _Route(
        "add_model",
        "POST",
        "/api/v1/system/ai/providers/openrouter/models",
        {"model_id": "vendor/chat-a"},
        True,
        _stub_add_model,
        200,
    ),
    _Route(
        "set_enabled",
        "PATCH",
        "/api/v1/system/ai/providers/openrouter/models/enabled",
        {"model_id": "vendor/chat-a", "enabled": True},
        True,
        _stub_set_enabled,
        200,
    ),
    _Route(
        "remove_model",
        "POST",
        "/api/v1/system/ai/providers/openrouter/models/remove",
        {"model_id": "vendor/chat-a"},
        True,
        _stub_remove_model,
        204,
    ),
    _Route(
        "put_defaults",
        "PUT",
        "/api/v1/system/ai/defaults",
        {
            "chat_provider": "openrouter",
            "chat_model": "vendor/chat-a",
            "embedding_provider": None,
            "embedding_model": None,
        },
        True,
        _stub_save_defaults,
        200,
    ),
)


def _request(
    client: TestClient,
    route: _Route,
    *,
    csrf: str | None = None,
) -> Any:
    headers: dict[str, str] = {}
    if route.needs_csrf and csrf is not None:
        headers["X-CSRF-Token"] = csrf
    return client.request(
        route.method,
        route.path,
        json=route.json,
        headers=headers or None,
    )


@pytest.mark.parametrize("route", _ROUTES, ids=lambda r: r.name)
def test_unauthenticated_system_ai_route_is_401(auth_env, route: _Route) -> None:
    response = _request(_client(), route)
    assert response.status_code == 401
    assert _SECRET not in response.text


@pytest.mark.parametrize("route", _ROUTES, ids=lambda r: r.name)
def test_lacking_system_settings_manage_is_403(
    auth_env, route: _Route
) -> None:
    client, csrf = _user_without_manage(auth_env)
    response = _request(client, route, csrf=csrf)
    assert response.status_code == 403
    assert response.json()["detail"] == "Forbidden."
    assert _SECRET not in response.text


@pytest.mark.parametrize("route", _ROUTES, ids=lambda r: r.name)
def test_with_system_settings_manage_invokes_handler(
    auth_env, monkeypatch: pytest.MonkeyPatch, route: _Route
) -> None:
    assert route.stub is not None
    invoked = route.stub(monkeypatch)
    client, csrf = _user_with_manage(auth_env)
    response = _request(client, route, csrf=csrf)
    assert response.status_code == route.allowed_status, response.text
    assert _SECRET not in response.text
    if route.name.startswith("list_") or route.name == "get_defaults":
        if route.name == "list_providers":
            invoked.list_provider_cards.assert_called_once()
        elif route.name == "list_models":
            invoked.list_models.assert_called_once()
        elif route.name == "list_eligible":
            invoked.list_eligible_default_models.assert_called_once()
        else:
            invoked.get_defaults.assert_called_once()
    else:
        invoked.assert_called()


@pytest.mark.parametrize("role", ["workspace_admin", "member", "viewer"])
@pytest.mark.parametrize(
    "route",
    [_ROUTES[0], _ROUTES[7], _ROUTES[10], _ROUTES[16]],
    ids=lambda r: r.name,
)
def test_workspace_roles_lack_system_settings_manage(
    auth_env, role: str, route: _Route
) -> None:
    """Regression: workspace roles do not receive system.settings.manage."""
    store = build_auth_store(get_settings())
    user = store.create_user(role, "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role=role)
    client, csrf = _login(role)
    response = _request(client, route, csrf=csrf)
    assert response.status_code == 403
    assert _SECRET not in response.text
