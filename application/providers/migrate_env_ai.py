"""Fill-gaps migration of env AI settings into deployment Provider registry (#466)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from application.providers.profiles import EnvAiFallbackView, map_env_fallback_profile
from domain.providers.capabilities import Purpose
from domain.providers.credentials import key_hint_for_secret, new_credential_id
from domain.providers.errors import (
    ProfileActivationError,
    ProfileNotFoundError,
    ProfileValidationError,
)
from domain.providers.ports import DeploymentCredentialStore, SystemAiProvidersRepository
from domain.providers.profiles import validate_base_url
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_PROBE_TIMEOUT,
    SystemAiDefaults,
)

__all__ = [
    "ACTOR_MIGRATE_ENV_AI",
    "CAPABILITY_SOURCE_MIGRATION_ENV",
    "EnvAiMigrationInput",
    "MigrateEnvAiError",
    "MigrateEnvAiResult",
    "MigrateEnvAiToDeployment",
]

ACTOR_MIGRATE_ENV_AI = "system:migrate-env-ai"
CAPABILITY_SOURCE_MIGRATION_ENV = "migration:env"


class MigrateEnvAiError(Exception):
    """Fail-closed migration error (non-secret message)."""


@dataclass(frozen=True, slots=True)
class EnvAiMigrationInput:
    """Env-derived migration inputs (may include secrets; never log)."""

    llm_provider: str
    openrouter_api_key: str | None
    openrouter_base_url: str | None
    openrouter_timeout: float
    openrouter_models: tuple[str, ...]
    openrouter_model: str | None
    openrouter_embedding_model: str | None
    ollama_base_url: str | None
    ollama_timeout: float
    ollama_probe_timeout: float
    ollama_model: str | None
    vault_configured: bool
    openai_model: str | None = None
    anthropic_model: str | None = None
    gemini_model: str | None = None
    gemini_embedding_model: str | None = None
    openai_embedding_model: str | None = None


@dataclass(frozen=True, slots=True)
class MigrateEnvAiResult:
    skipped: bool
    skip_reason: str | None = None
    openrouter_credential_inserted: bool = False
    openrouter_connection_created: bool = False
    ollama_connection_created: bool = False
    models_ensured: int = 0
    defaults_written: bool = False


@dataclass(frozen=True, slots=True)
class _ModelSpec:
    supports_chat: bool
    supports_embedding: bool
    capability_status: str


class MigrateEnvAiToDeployment:
    """Gap-fill env → SQL Provider registry. SQL wins; never overwrite evidence."""

    def __init__(
        self,
        *,
        providers: SystemAiProvidersRepository,
        credentials: DeploymentCredentialStore,
        new_id: Callable[[], str] = new_credential_id,
    ) -> None:
        self._providers = providers
        self._credentials = credentials
        self._new_id = new_id

    def execute(self, request: EnvAiMigrationInput) -> MigrateEnvAiResult:
        configured = _deployment_ai_configured(
            self._providers, self._providers.get_defaults()
        )
        if not configured:
            skip = _env_coverage_skip_reason(request, self._credentials)
            if skip is not None:
                return MigrateEnvAiResult(skipped=True, skip_reason=skip)

        try:
            return self._execute_writes(request)
        except ProfileValidationError as error:
            # Empty registry: invalid env (e.g. non-loopback HTTP Ollama URL) must
            # soft-skip so Compose oneshot stays exit 0. Gap-fill on an already
            # configured registry stays fail-closed.
            if not configured:
                return MigrateEnvAiResult(
                    skipped=True,
                    skip_reason=f"skipped: {error}",
                )
            raise

    def _execute_writes(self, request: EnvAiMigrationInput) -> MigrateEnvAiResult:
        openrouter_card = self._providers.get_provider_card("openrouter")
        openrouter_blocked = openrouter_card is not None and openrouter_card.status in {
            "disabled",
            "revoked",
        }

        credential_inserted = False
        openrouter_created = False
        ollama_created = False
        models_ensured = 0

        if not openrouter_blocked:
            credential_inserted = self._maybe_insert_openrouter_credential(request)
            if openrouter_card is None:
                active = self._credentials.get_active("openrouter")
                if active is not None:
                    self._providers.upsert_openrouter(
                        base_url=request.openrouter_base_url,
                        request_timeout=float(request.openrouter_timeout),
                        api_key=None,
                        actor_user_id=ACTOR_MIGRATE_ENV_AI,
                    )
                    openrouter_created = True
                    openrouter_card = self._providers.get_provider_card("openrouter")

        ollama_card = self._providers.get_provider_card("ollama")
        if ollama_card is None and _env_requests_ollama(request):
            self._providers.upsert_ollama(
                base_url=request.ollama_base_url,
                request_timeout=float(request.ollama_timeout),
                probe_timeout=float(
                    request.ollama_probe_timeout or DEFAULT_OLLAMA_PROBE_TIMEOUT
                ),
            )
            ollama_created = True
            ollama_card = self._providers.get_provider_card("ollama")

        if (
            not openrouter_blocked
            and openrouter_card is not None
            and openrouter_card.status == "active"
        ):
            models_ensured += self._ensure_openrouter_models(request)

        if ollama_card is not None and ollama_card.status == "active":
            models_ensured += self._ensure_ollama_chat_model(request)

        defaults_written = self._maybe_save_defaults(request)

        return MigrateEnvAiResult(
            skipped=False,
            openrouter_credential_inserted=credential_inserted,
            openrouter_connection_created=openrouter_created,
            ollama_connection_created=ollama_created,
            models_ensured=models_ensured,
            defaults_written=defaults_written,
        )

    def _maybe_insert_openrouter_credential(
        self, request: EnvAiMigrationInput
    ) -> bool:
        if self._credentials.get_active("openrouter") is not None:
            return False
        secret = (request.openrouter_api_key or "").strip() or None
        if secret is None:
            return False
        if not request.vault_configured:
            # Soft-skip: Compose oneshot must stay exit 0 when vault is optional.
            # OpenRouter-as-chat without a storable key is handled by preflight.
            return False
        self._credentials.insert_active(
            credential_id=self._new_id(),
            provider="openrouter",
            plaintext_secret=secret,
            key_hint=key_hint_for_secret(secret),
            created_by=ACTOR_MIGRATE_ENV_AI,
        )
        return True

    def _ensure_openrouter_models(self, request: EnvAiMigrationInput) -> int:
        specs = _openrouter_model_specs(request)
        ensured = 0
        for model_id, spec in specs.items():
            verified = spec.capability_status == "verified"
            before = {
                m.model_id: m for m in self._providers.list_models("openrouter")
            }
            self._providers.ensure_model_row(
                "openrouter",
                model_id,
                enabled=True,
                supports_chat=spec.supports_chat,
                supports_embedding=spec.supports_embedding,
                capability_status=spec.capability_status,  # type: ignore[arg-type]
                availability="available",
                capability_source=CAPABILITY_SOURCE_MIGRATION_ENV,
                verified_at=_now_iso() if verified else None,
            )
            if model_id not in before:
                ensured += 1
        return ensured

    def _ensure_ollama_chat_model(self, request: EnvAiMigrationInput) -> int:
        model_id = (request.ollama_model or "").strip() or None
        if not model_id:
            return 0
        if request.llm_provider.strip().casefold() != "ollama":
            return 0
        before = {m.model_id for m in self._providers.list_models("ollama")}
        self._providers.ensure_model_row(
            "ollama",
            model_id,
            enabled=True,
            supports_chat=True,
            supports_embedding=False,
            capability_status="verified",
            availability="available",
            capability_source=CAPABILITY_SOURCE_MIGRATION_ENV,
            verified_at=_now_iso(),
        )
        return 0 if model_id in before else 1

    def _maybe_save_defaults(self, request: EnvAiMigrationInput) -> bool:
        defaults = self._providers.get_defaults()
        if defaults.configuration_requires_attention:
            return False
        chat_set = bool(defaults.chat_provider and defaults.chat_model)
        emb_set = bool(defaults.embedding_provider and defaults.embedding_model)
        if chat_set and emb_set:
            return False

        desired_chat = _desired_chat_pair(request)
        desired_emb = _desired_embedding_pair(request)
        filling_chat = not chat_set and desired_chat is not None
        filling_emb = not emb_set and desired_emb is not None
        if not filling_chat and not filling_emb:
            return False

        if chat_set:
            chat_provider, chat_model = defaults.chat_provider, defaults.chat_model
        elif filling_chat:
            assert desired_chat is not None
            chat_provider, chat_model = desired_chat
            if not _pair_eligible(
                self._providers, chat_provider, chat_model, "chat"
            ):
                return False
        else:
            chat_provider, chat_model = None, None

        if emb_set:
            emb_provider, emb_model = (
                defaults.embedding_provider,
                defaults.embedding_model,
            )
        elif filling_emb:
            assert desired_emb is not None
            emb_provider, emb_model = desired_emb
            if not _pair_eligible(
                self._providers, emb_provider, emb_model, "embedding"
            ):
                # Env embedding that still works (API key present) must not be
                # turned off by chat-only SQL defaults. Preflight skips empty
                # registries in that case; refuse here as defense in depth.
                if (request.openrouter_api_key or "").strip():
                    return False
                # No key → env embedding cannot resolve; omit embedding and
                # continue with chat gap-fill (Ollama-only installs).
                emb_provider, emb_model = None, None
                filling_emb = False
        else:
            emb_provider, emb_model = None, None

        if not filling_chat and not filling_emb:
            return False

        # save_defaults writes both pairs; require pass-through side to stay valid
        # when one purpose was already set.
        if chat_set and not _pair_eligible(
            self._providers, chat_provider, chat_model, "chat"
        ):
            return False
        if emb_set and not _pair_eligible(
            self._providers, emb_provider, emb_model, "embedding"
        ):
            return False

        self._providers.save_defaults(
            chat_provider=chat_provider,
            chat_model=chat_model,
            embedding_provider=emb_provider,
            embedding_model=emb_model,
        )
        return True


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _deployment_ai_configured(
    providers: SystemAiProvidersRepository, defaults: SystemAiDefaults
) -> bool:
    if (
        defaults.chat_provider
        or defaults.chat_model
        or defaults.embedding_provider
        or defaults.embedding_model
    ):
        return True
    return bool(providers.list_provider_cards())


def _fallback_view(request: EnvAiMigrationInput) -> EnvAiFallbackView:
    return EnvAiFallbackView(
        llm_provider=request.llm_provider,
        openrouter_model=request.openrouter_model,
        openrouter_base_url=request.openrouter_base_url,
        openrouter_embedding_model=request.openrouter_embedding_model,
        ollama_model=request.ollama_model,
        ollama_base_url=request.ollama_base_url,
        openai_model=request.openai_model,
        openai_embedding_model=request.openai_embedding_model,
        anthropic_model=request.anthropic_model,
        gemini_model=request.gemini_model,
        gemini_embedding_model=request.gemini_embedding_model,
    )


def _env_resolves(purpose: Purpose, request: EnvAiMigrationInput) -> bool:
    try:
        map_env_fallback_profile(_fallback_view(request), purpose)
        return True
    except (ProfileNotFoundError, ProfileActivationError):
        return False


def _env_coverage_skip_reason(
    request: EnvAiMigrationInput, credentials: DeploymentCredentialStore
) -> str | None:
    """Return skip reason when env cannot be fully represented in SQL.

    Never write a partial registry on an empty install when that would turn off
    env fallback for a purpose that still works from env (e.g. embedding via
    OPENROUTER_API_KEY). Settings' embedding default is migrated when OpenRouter
    is representable; it alone does not block Ollama-only migration when no
    OpenRouter key is present.
    """
    if _env_requests_ollama(request) and not _ollama_base_url_storable(request):
        return "skipped: env not fully representable"

    chat_resolves = _env_resolves("chat", request)

    if chat_resolves:
        provider = request.llm_provider.strip().casefold()
        if provider not in {"openrouter", "ollama"}:
            return "skipped: env not fully representable"
        if provider == "openrouter" and not _can_provide_openrouter_credential(
            request, credentials
        ):
            if _openrouter_env_key_needs_vault(request, credentials):
                return (
                    "skipped: credential vault master key required to migrate "
                    "OpenRouter API key"
                )
            return "skipped: env not fully representable"
        if _env_embedding_unrepresentable_but_usable(request, credentials):
            if _openrouter_env_key_needs_vault(request, credentials):
                return (
                    "skipped: credential vault master key required to migrate "
                    "OpenRouter API key"
                )
            return "skipped: env not fully representable"
        return None

    # No representable chat: skip when embedding alone would need OpenRouter
    # without a credential (nothing useful to migrate).
    if _env_resolves("embedding", request) and not _can_provide_openrouter_credential(
        request, credentials
    ):
        if _openrouter_env_key_needs_vault(request, credentials):
            return (
                "skipped: credential vault master key required to migrate "
                "OpenRouter API key"
            )
        return "skipped: env not fully representable"

    return None


def _env_requests_ollama(request: EnvAiMigrationInput) -> bool:
    """True when env evidence justifies creating an Ollama connection."""
    if (request.ollama_base_url or "").strip():
        return True
    if request.llm_provider.strip().casefold() != "ollama":
        return False
    return bool((request.ollama_model or "").strip())


def _ollama_base_url_storable(request: EnvAiMigrationInput) -> bool:
    """False when OLLAMA_BASE_URL cannot be stored (non-loopback plain HTTP)."""
    raw = (request.ollama_base_url or "").strip() or None
    if raw is None:
        return True
    try:
        validate_base_url("ollama", raw)
    except ProfileValidationError:
        return False
    return True


def _env_embedding_unrepresentable_but_usable(
    request: EnvAiMigrationInput, credentials: DeploymentCredentialStore
) -> bool:
    """True when env embedding works today but cannot be moved into SQL."""
    if not _env_resolves("embedding", request):
        return False
    if _can_provide_openrouter_credential(request, credentials):
        return False
    # Reveal needs OPENROUTER_API_KEY; Settings default alone is not usable.
    return bool((request.openrouter_api_key or "").strip())


def _openrouter_env_key_needs_vault(
    request: EnvAiMigrationInput, credentials: DeploymentCredentialStore
) -> bool:
    """True when env has an OpenRouter key that cannot be stored without the vault."""
    if credentials.get_active("openrouter") is not None:
        return False
    if not (request.openrouter_api_key or "").strip():
        return False
    return not request.vault_configured


def _can_provide_openrouter_credential(
    request: EnvAiMigrationInput, credentials: DeploymentCredentialStore
) -> bool:
    if credentials.get_active("openrouter") is not None:
        return True
    secret = (request.openrouter_api_key or "").strip()
    if not secret:
        return False
    return request.vault_configured


def _openrouter_model_specs(request: EnvAiMigrationInput) -> dict[str, _ModelSpec]:
    specs: dict[str, _ModelSpec] = {}
    for raw in request.openrouter_models:
        mid = raw.strip() if isinstance(raw, str) else ""
        if not mid:
            continue
        specs[mid] = _ModelSpec(
            supports_chat=False,
            supports_embedding=False,
            capability_status="unverified",
        )

    chat_mid = (request.openrouter_model or "").strip() or None
    if chat_mid and request.llm_provider.strip().casefold() == "openrouter":
        prior = specs.get(chat_mid)
        specs[chat_mid] = _ModelSpec(
            supports_chat=True,
            supports_embedding=bool(prior and prior.supports_embedding),
            capability_status="verified",
        )

    emb_mid = (request.openrouter_embedding_model or "").strip() or None
    if emb_mid:
        prior = specs.get(emb_mid)
        specs[emb_mid] = _ModelSpec(
            supports_chat=bool(prior and prior.supports_chat),
            supports_embedding=True,
            capability_status="verified",
        )
    return specs


def _desired_chat_pair(
    request: EnvAiMigrationInput,
) -> tuple[str, str] | None:
    provider = request.llm_provider.strip().casefold()
    if provider == "openrouter":
        model = (request.openrouter_model or "").strip() or None
        if model:
            return "openrouter", model
        return None
    if provider == "ollama":
        model = (request.ollama_model or "").strip() or None
        if model:
            return "ollama", model
        return None
    return None


def _desired_embedding_pair(
    request: EnvAiMigrationInput,
) -> tuple[str, str] | None:
    model = (request.openrouter_embedding_model or "").strip() or None
    if model:
        return "openrouter", model
    return None


def _pair_eligible(
    providers: SystemAiProvidersRepository,
    provider: str | None,
    model: str | None,
    purpose: str,
) -> bool:
    if provider is None and model is None:
        return True
    if provider is None or model is None:
        return False
    card = providers.get_provider_card(provider)
    if card is None or card.status != "active":
        return False
    eligible = {
        m.model_id
        for m in providers.list_eligible_default_models(provider, purpose=purpose)
    }
    return model in eligible
