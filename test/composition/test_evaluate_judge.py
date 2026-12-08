"""Live eval composition refuses DeterministicChatModel as the answer model."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

from application.errors import ApplicationValidationError, ConfigurationError, ObservationIntegrityError
from composition.evaluate import (
    JudgeSkipped,
    LiveObservedRagSession,
    load_rag_judge_baseline,
    reject_deterministic_answer_model,
    run_rag_judge,
)
from domain.errors import ProviderError
from infrastructure.config import load_settings
from infrastructure.eval.deterministic_chat import DeterministicChatModel


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setattr("infrastructure.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("RAG_JUDGE_PROVIDER", raising=False)
    monkeypatch.delenv("RAG_JUDGE_MODEL", raising=False)
    monkeypatch.delenv("HTTP_CORS_ORIGINS", raising=False)
    return monkeypatch


def test_reject_deterministic_answer_model() -> None:
    with pytest.raises(ConfigurationError, match="DeterministicChatModel"):
        reject_deterministic_answer_model(DeterministicChatModel())


def test_auto_never_fakes(env: pytest.MonkeyPatch) -> None:
    settings = load_settings()
    with pytest.raises(
        JudgeSkipped,
        match=(
            "System AI Settings.*refusing to substitute fake scores"
            "|refusing to substitute fake scores.*System AI Settings"
        ),
    ):
        run_rag_judge("auto", (), settings=settings)
    with pytest.raises(JudgeSkipped) as caught:
        run_rag_judge("auto", (), settings=settings)
    message = str(caught.value)
    assert "RAG_JUDGE" not in message
    assert "transitional" not in message.lower()
    assert "System AI Settings" in message
    assert "refusing to substitute fake scores" in message


def test_build_judge_chat_model_env_only_is_not_ready_and_fails_closed(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Env-only RAG_JUDGE_* never marks ready and never builds a Judge (#577)."""
    from composition.evaluate import build_judge_chat_model
    from infrastructure.config import judge_config_ready

    catalog = tmp_path / "catalog.sqlite"
    catalog.touch()
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog))
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_eval")
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "openai/gpt-4o-mini")
    env.setenv("OPENROUTER_API_KEY", "sk-judge-env")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    env.setenv("WORKSPACE_AI_ENV_FALLBACK", "1")
    settings = load_settings()
    assert judge_config_ready(settings) is False
    with pytest.raises(ConfigurationError, match="Configure the default Judge"):
        build_judge_chat_model(settings)


def test_run_rag_judge_live_wraps_ineligible_settings_as_configuration_error(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Ineligible saved Judge fails closed with ConfigurationError (#576/#577)."""
    import base64
    import sqlite3

    from domain.providers.model_capabilities import ModelCapability
    from infrastructure.config import judge_config_ready
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    catalog = tmp_path / "catalog.sqlite"
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog))
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_eval")
    env.setenv(
        "WORKSPACE_CREDENTIAL_MASTER_KEY",
        base64.b64encode(b"\x55" * 32).decode(),
    )
    env.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")
    # Decoy env must not resurrect readiness after Settings become ineligible.
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "openai/gpt-4o-mini")
    env.setenv("OPENROUTER_API_KEY", "sk-judge-env")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

    settings = load_settings()
    repo = SqlSystemAiProvidersRepository(
        catalog,
        crypto=SecretCrypto(
            master_key=settings.credential_vault.master_key,
            key_version=settings.credential_vault.key_version,
        ),
    )
    repo.upsert_openrouter(
        base_url=None,
        request_timeout=60,
        api_key="sk-settings",
        actor_user_id="usr_admin",
    )
    seed_catalog_models(
        repo,
        "openrouter",
        [("openai/gpt-4o-mini", frozenset({ModelCapability.CHAT}))],
        enabled=True,
    )
    repo.save_defaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        judge_update=("openrouter", "openai/gpt-4o-mini"),
    )
    connection = sqlite3.connect(catalog)
    try:
        connection.execute(
            "UPDATE deployment_ai_provider_models SET enabled = 0 "
            "WHERE provider = ? AND model_id = ?",
            ("openrouter", "openai/gpt-4o-mini"),
        )
        connection.commit()
    finally:
        connection.close()

    settings = load_settings()
    assert judge_config_ready(settings) is False
    with pytest.raises(
        ConfigurationError,
        match=(
            "Configure the default Judge|no longer eligible|requires attention"
        ),
    ):
        run_rag_judge("live", (), settings=settings)


def test_injected_judge_runs_without_settings_or_env_metadata(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Injected judge= skips Settings Judge and never reads RAG_JUDGE_* (#577)."""
    from application.rag_judge_contracts import AnswerRunMetadata
    from test.fixtures.rag_judge import coverage_cases, observations_for, scripted_judge

    catalog = tmp_path / "catalog.sqlite"
    catalog.touch()
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog))
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_eval")
    env.setenv("RAG_JUDGE_PROVIDER", "openrouter")
    env.setenv("RAG_JUDGE_MODEL", "decoy-env-judge")
    env.setenv("RAG_JUDGE_SEED", "99")
    env.setenv("OPENROUTER_API_KEY", "sk-judge-env")
    env.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

    cases = coverage_cases()
    observations = observations_for(cases)

    class _Runner:
        def execute(self, case):
            return observations[case.id]

    session = LiveObservedRagSession(
        runner=_Runner(),
        answer_meta=AnswerRunMetadata(provider="openrouter", model="answer-model"),
        persist_path=tmp_path,
        rewriter="openrouter-rewrite",
        embedding_model="embed-model",
    )

    @contextmanager
    def _fake_session(*args, **kwargs):
        del args, kwargs
        yield session

    env.setattr("composition.evaluate.live_observed_rag_session", _fake_session)
    report = run_rag_judge(
        "live",
        cases,
        settings=load_settings(),
        judge=scripted_judge('{"score": 1.0, "explanation": "ok"}'),
        baseline_path=tmp_path / "missing-baseline.json",
    )
    assert report.judge.provider == "injected"
    assert report.judge.model == "injected"
    assert not hasattr(report.judge, "seed_configured")
    assert not hasattr(report.judge, "seed_applied")
    from application.evaluate_rag import rag_judge_report_to_dict

    payload = rag_judge_report_to_dict(report)
    assert "seed_configured" not in payload["judge"]
    assert "seed_applied" not in payload["judge"]
    assert payload["judge"]["provider"] == "injected"
    assert payload["judge"]["model"] == "injected"


def test_load_baseline_rejects_non_utf8(tmp_path: Path) -> None:
    path = tmp_path / "rag-judge-baseline.json"
    path.write_bytes(b"\xff\xfe{not-utf8")
    with pytest.raises(ApplicationValidationError, match="UTF-8"):
        load_rag_judge_baseline(path)


def test_one_failed_observation_does_not_abort_remaining(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from application.rag_judge_contracts import AnswerRunMetadata
    from test.fixtures.rag_judge import (
        coverage_cases,
        observations_for,
        scripted_judge,
    )

    cases = coverage_cases()
    observations = observations_for(cases)
    seen: list[str] = []

    class _Runner:
        def execute(self, case):
            seen.append(case.id)
            if case.id == "cross":
                raise ProviderError("sk-secret-token")
            return observations[case.id]

    session = LiveObservedRagSession(
        runner=_Runner(),
        answer_meta=AnswerRunMetadata(provider="openrouter", model="answer-model"),
        persist_path=tmp_path,
        rewriter="openrouter-rewrite",
        embedding_model="embed-model",
    )

    @contextmanager
    def _fake_session(*args, **kwargs):
        del args, kwargs
        yield session

    env.setattr("composition.evaluate.live_observed_rag_session", _fake_session)
    report = run_rag_judge(
        "live",
        cases,
        settings=load_settings(),
        judge=scripted_judge('{"score": 1.0, "explanation": "ok"}'),
        baseline_path=tmp_path / "missing-baseline.json",
    )
    assert seen == [case.id for case in cases]
    cross = next(item for item in report.results if item.case_id == "cross")
    assert cross.error_type == "judge_error"
    scored = next(item for item in report.results if item.case_id == "irr")
    assert scored.metrics["faithfulness"].status == "scored"
    assert "sk-secret-token" not in str(report)


def test_observation_integrity_is_logged_without_error_text(
    env: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import json
    import logging

    from application.rag_judge_contracts import AnswerRunMetadata
    from test.fixtures.rag_judge import coverage_cases, observations_for, scripted_judge

    cases = coverage_cases()
    observations = observations_for(cases)

    class _Runner:
        def execute(self, case):
            if case.id == "cross":
                raise ObservationIntegrityError("generation_hits missing for case cross")
            return observations[case.id]

    session = LiveObservedRagSession(
        runner=_Runner(),
        answer_meta=AnswerRunMetadata(provider="openrouter", model="answer-model"),
        persist_path=tmp_path,
        rewriter="openrouter-rewrite",
        embedding_model="embed-model",
    )

    @contextmanager
    def _fake_session(*args, **kwargs):
        del args, kwargs
        yield session

    env.setattr("composition.evaluate.live_observed_rag_session", _fake_session)
    with caplog.at_level(logging.INFO, logger="composition.evaluate"):
        report = run_rag_judge(
            "live",
            cases,
            settings=load_settings(),
            judge=scripted_judge('{"score": 1.0, "explanation": "ok"}'),
            baseline_path=tmp_path / "missing-baseline.json",
        )
    cross = next(item for item in report.results if item.case_id == "cross")
    assert cross.error_type == "observation_integrity"
    records = [json.loads(record.message) for record in caplog.records]
    observe = next(item for item in records if item.get("operation") == "judge_observe")
    assert observe["error_type"] == "observation_integrity"
    assert observe["case_id"] == "cross"
    assert "generation_hits missing" not in caplog.text


def test_input_rejected_is_judge_error_not_integrity(
    env: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import json
    import logging

    from application.errors import InputRejectedError
    from application.rag_judge_contracts import AnswerRunMetadata
    from test.fixtures.rag_judge import coverage_cases, observations_for, scripted_judge

    cases = coverage_cases()
    observations = observations_for(cases)

    class _Runner:
        def execute(self, case):
            if case.id == "cite":
                raise InputRejectedError("query rejected")
            return observations[case.id]

    session = LiveObservedRagSession(
        runner=_Runner(),
        answer_meta=AnswerRunMetadata(provider="openrouter", model="answer-model"),
        persist_path=tmp_path,
        rewriter="openrouter-rewrite",
        embedding_model="embed-model",
    )

    @contextmanager
    def _fake_session(*args, **kwargs):
        del args, kwargs
        yield session

    env.setattr("composition.evaluate.live_observed_rag_session", _fake_session)
    with caplog.at_level(logging.INFO, logger="composition.evaluate"):
        report = run_rag_judge(
            "live",
            cases,
            settings=load_settings(),
            judge=scripted_judge('{"score": 1.0, "explanation": "ok"}'),
            baseline_path=tmp_path / "missing-baseline.json",
        )
    cite = next(item for item in report.results if item.case_id == "cite")
    assert cite.error_type == "judge_error"
    records = [json.loads(record.message) for record in caplog.records]
    observe = next(
        item
        for item in records
        if item.get("operation") == "judge_observe" and item.get("case_id") == "cite"
    )
    assert observe["error_type"] == "judge_error"
    assert observe["exception_type"] == "InputRejectedError"
