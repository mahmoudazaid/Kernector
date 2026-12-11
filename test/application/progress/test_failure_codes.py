"""Failure-code mapping for wrapped connector/ingest errors (ADR 0019 §3)."""

from __future__ import annotations

from functools import partial

import pytest

from application.errors import InputRejectedError
from application.ingest_knowledge import IngestFailure
from application.progress.failure_codes import CLIENT_ERRORS, classify_failure
from application.progress.lifecycle import OperationLifecycle
from composition.errors import (
    ConnectorSyncError,
    GitHubConnectorSyncError,
    JiraConnectorSyncError,
)
from composition.software_delivery.chat import ToolRunFailedError
from composition.test_design.errors import TestDesignValidationError
from domain.errors import (
    ConnectorAuthError,
    ConnectorRateLimitError,
    ConnectorUnavailableError,
    DomainValidationError,
    ProviderRateLimitError,
    ToolApprovalNotFoundError,
)
from domain.progress import OperationStatus
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.application.progress.conftest import ALICE, OP_1, WS


def _raised(wrapper: BaseException, cause: BaseException) -> BaseException:
    try:
        raise wrapper from cause
    except type(wrapper) as caught:
        return caught


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (
            _raised(
                GitHubConnectorSyncError("sync failed"),
                ConnectorRateLimitError("slow down"),
            ),
            "rate_limited",
        ),
        (
            _raised(
                JiraConnectorSyncError("sync failed"),
                ConnectorAuthError("reauth"),
            ),
            "auth_failed",
        ),
        (
            _raised(
                ConnectorSyncError("sync failed"),
                ConnectorUnavailableError("down"),
            ),
            "unavailable",
        ),
        (
            IngestFailure(
                "embed failed",
                vector_mutation_started=False,
                cause=ProviderRateLimitError("throttled"),
            ),
            "rate_limited",
        ),
    ],
)
def test_classify_failure_maps_wrapped_sync_and_ingest_causes(
    error: BaseException, code: str
) -> None:
    assert classify_failure(error) == code


def test_classify_failure_ignores_cycles_and_stays_operation_failed() -> None:
    first = RuntimeError("outer")
    second = RuntimeError("inner")
    first.__cause__ = second
    second.__cause__ = first
    assert classify_failure(first) == "operation_failed"


@pytest.mark.parametrize(
    "error",
    [
        DomainValidationError("internal invariant"),
        _raised(
            ToolRunFailedError("A tool failed during the run."),
            DomainValidationError("wrapped domain"),
        ),
        IngestFailure(
            "ingest failed",
            vector_mutation_started=False,
            cause=DomainValidationError("wrapped domain"),
        ),
        ValueError("generic client-shaped message"),
    ],
)
def test_classify_failure_does_not_map_valueerror_causes_to_invalid_request(
    error: BaseException,
) -> None:
    assert classify_failure(error) == "operation_failed"


@pytest.mark.parametrize(
    "error",
    [
        InputRejectedError("bad upload"),
        ToolApprovalNotFoundError("missing"),
    ],
)
def test_classify_failure_maps_outermost_client_errors(
    error: BaseException,
) -> None:
    assert classify_failure(error) == "invalid_request"


def test_classify_failure_accepts_extended_client_errors() -> None:
    classify = partial(
        classify_failure,
        client_errors=(*CLIENT_ERRORS, TestDesignValidationError),
    )
    assert classify(TestDesignValidationError("bad draft")) == "invalid_request"
    assert (
        classify(
            _raised(
                ToolRunFailedError("A tool failed during the run."),
                TestDesignValidationError("wrapped"),
            )
        )
        == "operation_failed"
    )


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (
            _raised(
                GitHubConnectorSyncError("sync failed"),
                ConnectorRateLimitError("slow down"),
            ),
            "rate_limited",
        ),
        (
            _raised(
                JiraConnectorSyncError("sync failed"),
                ConnectorAuthError("reauth"),
            ),
            "auth_failed",
        ),
        (
            _raised(
                ConnectorSyncError("sync failed"),
                ConnectorUnavailableError("down"),
            ),
            "unavailable",
        ),
        (
            IngestFailure(
                "embed failed",
                vector_mutation_started=True,
                cause=ProviderRateLimitError("throttled"),
            ),
            "rate_limited",
        ),
    ],
)
def test_lifecycle_records_code_from_wrapped_sync_or_ingest_error(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    error: BaseException,
    code: str,
) -> None:
    with pytest.raises(type(error)):
        with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
            raise error
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.FAILED
    assert snapshot.error_code == code
