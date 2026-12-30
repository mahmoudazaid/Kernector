"""ContractChangeSource façade over an injected runner."""

from __future__ import annotations

import json

from domain.contract_change.errors import TransientComparisonError
from domain.contract_change.models import CompatibilityClassification, Completeness
from infrastructure.contract_change.oasdiff_change_source import OasdiffContractChangeSource
from infrastructure.contract_change.runner import EngineRun
from test.domain.contract_change.conftest import make_document, make_spec

import pytest


class _Runner:
    def __init__(self, run: EngineRun) -> None:
        self.run = run
        self.calls = 0

    def run_changelog(self, *, baseline: bytes, candidate: bytes, timeout_seconds: float) -> EngineRun:
        self.calls += 1
        return self.run


def test_precheck_does_not_call_the_runner() -> None:
    raw = b'{"openapi":"4.0.0","info":{"title":"t","version":"1"},"paths":{}}'
    spec = make_spec(make_document(raw))
    runner = _Runner(
        EngineRun(0, "[]", "", False, False, False)
    )
    source = OasdiffContractChangeSource(runner)
    evidence = source.compare(baseline=spec, candidate=spec)
    assert runner.calls == 0
    assert evidence.classification is CompatibilityClassification.UNKNOWN
    assert evidence.failed_side == "both"
    assert evidence.engine_name == "oasdiff"


def test_transient_runner_raises_and_is_not_evidence() -> None:
    spec = make_spec()
    runner = _Runner(
        EngineRun(
            exit_code=None,
            stdout="",
            stderr="",
            timed_out=False,
            truncated=False,
            transient=True,
            transient_message="docker missing",
        )
    )
    source = OasdiffContractChangeSource(runner)
    with pytest.raises(TransientComparisonError, match="docker missing"):
        source.compare(baseline=spec, candidate=spec)


def test_breaking_stdout_becomes_domain_evidence() -> None:
    baseline = make_spec(make_document(b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{"/a":{"get":{"responses":{"200":{"description":"ok"}}}}}}'))
    candidate = make_spec()
    stdout = json.dumps(
        [
            {
                "id": "api-path-removed-without-deprecation",
                "text": "removed GET /a",
                "level": 3,
                "operation": "GET",
                "path": "/a",
            }
        ]
    )
    runner = _Runner(EngineRun(1, stdout, "", False, False, False))
    evidence = OasdiffContractChangeSource(runner).compare(
        baseline=baseline, candidate=candidate
    )
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.changes[0].location == "GET /a"


def test_cyclic_schema_compare_does_not_recurse_without_bound() -> None:
    schemas = {
        f"S{index}": {
            "type": "object",
            "properties": {
                "next": {"$ref": f"#/components/schemas/S{(index + 1) % 1200}"}
            },
        }
        for index in range(1200)
    }
    paths = {
        f"/p{index}": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": f"#/components/schemas/S{index}"}
                            }
                        },
                    }
                }
            }
        }
        for index in range(1200)
    }
    raw = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": paths,
            "components": {"schemas": schemas},
        }
    ).encode("utf-8")
    spec = make_spec(make_document(raw))
    runner = _Runner(EngineRun(0, "[]", "", False, False, False))
    evidence = OasdiffContractChangeSource(runner).compare(
        baseline=spec, candidate=spec
    )
    assert evidence.classification in {
        CompatibilityClassification.NON_BREAKING,
        CompatibilityClassification.UNKNOWN,
    }


class _SequenceRunner:
    def __init__(self, runs: list[EngineRun]) -> None:
        self.runs = runs
        self.calls = 0

    def run_changelog(
        self, *, baseline: bytes, candidate: bytes, timeout_seconds: float
    ) -> EngineRun:
        run = self.runs[self.calls]
        self.calls += 1
        return run


def _lifecycle_specs() -> tuple[object, object]:
    baseline = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/a": {
                    "get": {
                        "x-stability-level": "alpha",
                        "responses": {"200": {"description": "ok"}},
                    }
                }
            },
        }
    ).encode("utf-8")
    candidate = json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {},
        }
    ).encode("utf-8")
    return make_spec(make_document(baseline)), make_spec(make_document(candidate))


_BREAKING_STDOUT = json.dumps(
    [
        {
            "id": "api-path-removed-without-deprecation",
            "text": "removed GET /a",
            "level": 3,
            "operation": "GET",
            "path": "/a",
        }
    ]
)
_PARTIAL_BREAKING_STDOUT = (
    '[{"id":"api-path-removed-without-deprecation","text":"removed GET /a",'
    '"level":3,"operation":"GET","path":"/a"},{"id":"unterminated"'
)
_INCOMPLETE_OBJECT_STDOUT = (
    '[{"id":"api-path-removed-without-deprecation","text":"removed GET /a"'
)


def _assert_breaking_incomplete(evidence) -> None:
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.completeness is Completeness.INCOMPLETE
    assert evidence.changes
    assert evidence.changes[0].change_id == "api-path-removed-without-deprecation"


def test_killed_second_lifecycle_run_keeps_first_run_breaking_findings() -> None:
    baseline, candidate = _lifecycle_specs()
    runner = _SequenceRunner(
        [
            EngineRun(1, _BREAKING_STDOUT, "", False, False, False),
            EngineRun(-9, _PARTIAL_BREAKING_STDOUT, "", False, False, False),
        ]
    )
    evidence = OasdiffContractChangeSource(runner).compare(
        baseline=baseline, candidate=candidate
    )
    _assert_breaking_incomplete(evidence)


def test_timed_out_second_lifecycle_run_keeps_first_run_breaking_findings() -> None:
    baseline, candidate = _lifecycle_specs()
    runner = _SequenceRunner(
        [
            EngineRun(1, _BREAKING_STDOUT, "", False, False, False),
            EngineRun(None, _PARTIAL_BREAKING_STDOUT, "", True, False, False),
        ]
    )
    evidence = OasdiffContractChangeSource(runner).compare(
        baseline=baseline, candidate=candidate
    )
    _assert_breaking_incomplete(evidence)


def test_truncated_second_lifecycle_run_keeps_salvaged_breaking_findings() -> None:
    baseline, candidate = _lifecycle_specs()
    runner = _SequenceRunner(
        [
            EngineRun(0, "[]", "", False, False, False),
            EngineRun(1, _PARTIAL_BREAKING_STDOUT, "", False, True, False),
        ]
    )
    evidence = OasdiffContractChangeSource(runner).compare(
        baseline=baseline, candidate=candidate
    )
    _assert_breaking_incomplete(evidence)


def test_truncated_first_lifecycle_run_keeps_second_run_breaking_findings() -> None:
    baseline, candidate = _lifecycle_specs()
    runner = _SequenceRunner(
        [
            EngineRun(1, _INCOMPLETE_OBJECT_STDOUT, "", False, True, False),
            EngineRun(1, _BREAKING_STDOUT, "", False, False, False),
        ]
    )
    evidence = OasdiffContractChangeSource(runner).compare(
        baseline=baseline, candidate=candidate
    )
    _assert_breaking_incomplete(evidence)
