"""Workload runners export to the recorder without composition imports."""

from __future__ import annotations

from infrastructure.eval.langfuse import InMemoryEvaluationRecorder
from spikes.langfuse_poc.runner import run_all


def test_run_all_workloads_with_in_memory_recorder() -> None:
    recorder = InMemoryEvaluationRecorder()
    result = run_all(recorder)
    assert result["A"]["workload"] == "A"
    assert len(result["A"]["runs"]) == 6
    assert result["B"]["scores"]["candidate_recall"] == 1.0
    assert result["C"]["scores"]["routing_accuracy"] == 1.0
    assert len(recorder.runs) >= 8  # 6 A + 1 B + 1 C
    assert "kernector.spike599.workload_a" in recorder.datasets
