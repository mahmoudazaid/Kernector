"""Run #599 frozen workloads and export scores via an EvaluationRecorder.

Does not import ``composition`` (LangChain-free path).
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from application.turn_routing import (
    WorkflowReadiness,
    WorkflowSignalResult,
    classify_turn,
)
from infrastructure.eval.langfuse import (
    EvaluationRecorder,
    RunRecord,
    ScoreRecord,
)
from spikes.langfuse_poc.scorers import (
    score_rag_against_gold,
    score_routing,
    score_test_design,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SPIKE_DATA = REPO_ROOT / "data" / "eval" / "spikes" / "599"


def _disable_vendor_tracing() -> None:
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _signals_for(key: str):
    def ready(hint: str):
        result = WorkflowSignalResult(
            workflow_hint=hint,
            readiness=WorkflowReadiness.READY,
            reason="workflow_ready",
        )
        return lambda request: result

    def incomplete(
        hint: str,
        reason: str = "incomplete_workflow",
        missing: tuple[str, ...] = ("selected_titles",),
    ):
        result = WorkflowSignalResult(
            workflow_hint=hint,
            readiness=WorkflowReadiness.INCOMPLETE,
            reason=reason,
            missing_fields=missing,
            clarification_context={
                "workflow_hint": hint,
                "missing_fields": missing,
            },
        )
        return lambda request: result

    if key == "none":
        return ()
    if key == "ready_drive":
        return (ready("drive_export"),)
    if key == "incomplete_drive":
        return (incomplete("drive_export"),)
    if key == "ready_td_incomplete_drive":
        return (ready("test_design"), incomplete("drive_export"))
    if key == "unavailable_drive":
        result = WorkflowSignalResult(
            workflow_hint="drive_export",
            readiness=WorkflowReadiness.INCOMPLETE,
            reason="tool_unavailable",
            missing_fields=(),
        )
        return (lambda request: result,)
    raise ValueError(f"unknown signals key: {key}")


def run_workload_a(
    recorder: EvaluationRecorder,
    *,
    metric_scores_by_case: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[str, Any]:
    """Export frozen Workload A observations and scores.

    When ``metric_scores_by_case`` is omitted, uses human gold scores as the
    recorded metric values (offline dry-run without a live Judge).
    """
    observations = _load_json(SPIKE_DATA / "outputs" / "workload_a.json")[
        "observations"
    ]
    gold = _load_json(SPIKE_DATA / "gold_rag.json")
    gold_by_id = {c["case_id"]: c["scores"] for c in gold["cases"]}
    dataset_items = []
    exported = []
    for obs in observations:
        case_id = obs["case_id"]
        run_id = f"A:{case_id}"
        recorder.record_run(
            RunRecord(
                run_id=run_id,
                name=f"workload-a:{case_id}",
                input_payload={
                    "query": obs["query"],
                    "retrieved_contexts": obs["retrieved_contexts"],
                },
                output_payload={"answer": obs["answer"]},
                metadata={"workload": "A", "case_id": case_id},
            )
        )
        metrics = (
            dict(metric_scores_by_case[case_id])
            if metric_scores_by_case and case_id in metric_scores_by_case
            else dict(gold_by_id[case_id])
        )
        for name, value, comment in score_rag_against_gold(case_id, metrics, gold):
            if name.endswith("__human_delta"):
                continue
            recorder.record_score(
                ScoreRecord(
                    run_id=run_id,
                    name=name,
                    value=float(value),
                    comment=comment,
                )
            )
        dataset_items.append(
            {
                "id": case_id,
                "input": {"query": obs["query"]},
                "expected_output": {"reference_answer": obs.get("reference_answer")},
            }
        )
        exported.append({"run_id": run_id, "metrics": metrics})
    recorder.ensure_dataset("kernector.spike599.workload_a", dataset_items)
    recorder.flush()
    return {"workload": "A", "runs": exported}


def run_workload_b(recorder: EvaluationRecorder) -> dict[str, Any]:
    payload = _load_json(SPIKE_DATA / "outputs" / "workload_b.json")
    gold = _load_json(SPIKE_DATA / "gold_test_design.json")
    scores = score_test_design(
        payload["draft"], payload["generated_cases"], gold
    )
    run_id = "B:spike599-td-draft-1"
    recorder.record_run(
        RunRecord(
            run_id=run_id,
            name="workload-b:test-design",
            input_payload={"draft_id": payload["draft"]["draft_id"]},
            output_payload={
                "candidates": payload["draft"]["candidates"],
                "generated_cases": payload["generated_cases"],
            },
            metadata={"workload": "B"},
        )
    )
    for name, value in scores.items():
        recorder.record_score(
            ScoreRecord(run_id=run_id, name=name, value=float(value))
        )
    recorder.ensure_dataset(
        "kernector.spike599.workload_b",
        [
            {
                "id": "spike599-td-draft-1",
                "input": {"ticket": "SPIKE-599"},
                "expected_output": {
                    "required_candidate_ids": gold["required_candidate_ids"]
                },
            }
        ],
    )
    recorder.flush()
    return {"workload": "B", "scores": scores}


def run_workload_c(recorder: EvaluationRecorder) -> dict[str, Any]:
    cases = _load_json(SPIKE_DATA / "routing_cases.json")["cases"]
    gold = _load_json(SPIKE_DATA / "gold_routing.json")
    decisions = []
    for case in cases:
        decision = classify_turn(
            case["query"], signals=_signals_for(case["signals"])
        )
        decisions.append(
            {
                "id": case["id"],
                "kind": decision.kind.value,
                "reason": decision.reason,
                "workflow_hint": decision.workflow_hint,
                "ambiguous": decision.ambiguous,
            }
        )
    scores = score_routing(decisions, gold)
    run_id = "C:routing-suite"
    recorder.record_run(
        RunRecord(
            run_id=run_id,
            name="workload-c:routing",
            input_payload={"cases": [c["id"] for c in cases]},
            output_payload={"decisions": decisions},
            metadata={"workload": "C"},
        )
    )
    recorder.record_score(
        ScoreRecord(
            run_id=run_id,
            name="routing_accuracy",
            value=float(scores["routing_accuracy"]),
        )
    )
    recorder.flush()
    return {"workload": "C", "scores": scores, "decisions": decisions}


def run_all(
    recorder: EvaluationRecorder,
    *,
    metric_scores_by_case: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[str, Any]:
    _disable_vendor_tracing()
    return {
        "A": run_workload_a(
            recorder, metric_scores_by_case=metric_scores_by_case
        ),
        "B": run_workload_b(recorder),
        "C": run_workload_c(recorder),
    }


def build_recorder_from_env() -> EvaluationRecorder:
    """Build Cloud or self-hosted Langfuse recorder from env, else in-memory."""
    from infrastructure.eval.langfuse.recorder import (
        InMemoryEvaluationRecorder,
        LangfuseClientConfig,
        LangfuseEvaluationRecorder,
    )

    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY", "").strip()
    host = os.environ.get(
        "LANGFUSE_HOST", "https://cloud.langfuse.com"
    ).strip()
    if public_key and secret_key:
        return LangfuseEvaluationRecorder(
            LangfuseClientConfig(
                public_key=public_key,
                secret_key=secret_key,
                host=host,
            )
        )
    return InMemoryEvaluationRecorder()


def main() -> int:
    _disable_vendor_tracing()
    recorder = build_recorder_from_env()
    result = run_all(recorder)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
