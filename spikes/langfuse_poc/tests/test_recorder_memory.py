"""In-memory evaluation recorder behaviour (TDD seam 2)."""

from __future__ import annotations

import pytest

from infrastructure.eval.langfuse import (
    InMemoryEvaluationRecorder,
    RunRecord,
    ScoreRecord,
)


def test_record_run_and_score_idempotently() -> None:
    recorder = InMemoryEvaluationRecorder()
    run = RunRecord(
        run_id="run-1",
        name="rag-irrelevant",
        input_payload={"query": "xylophone nebula flamingo quantum"},
        output_payload={"answer": "insufficient"},
        metadata={"workload": "A"},
    )
    assert recorder.record_run(run) == "run-1"
    recorder.record_score(
        ScoreRecord(run_id="run-1", name="faithfulness", value=1.0)
    )
    recorder.record_score(
        ScoreRecord(run_id="run-1", name="faithfulness", value=0.9)
    )
    assert len(recorder.scores) == 1
    assert recorder.scores[0].value == 0.9


def test_score_requires_existing_run() -> None:
    recorder = InMemoryEvaluationRecorder()
    with pytest.raises(KeyError):
        recorder.record_score(
            ScoreRecord(run_id="missing", name="x", value=0.1)
        )


def test_ensure_dataset_stores_items() -> None:
    recorder = InMemoryEvaluationRecorder()
    recorder.ensure_dataset(
        "spike599-rag",
        [{"id": "irrelevant-ask", "input": {"query": "q"}}],
    )
    assert "spike599-rag" in recorder.datasets
    assert recorder.datasets["spike599-rag"][0]["id"] == "irrelevant-ask"
