"""LangfuseEvaluationRecorder against a fake SDK client."""

from __future__ import annotations

from infrastructure.eval.langfuse import RunRecord, ScoreRecord
from infrastructure.eval.langfuse.recorder import (
    LangfuseClientConfig,
    LangfuseEvaluationRecorder,
)


class _FakeSpan:
    def __init__(self) -> None:
        self.trace_id = "trace-abc"
        self.ended = False
        self.output = None

    def update(self, **kwargs):
        self.output = kwargs.get("output")

    def end(self) -> None:
        self.ended = True


class _FakeLangfuse:
    def __init__(self) -> None:
        self.spans: list[dict] = []
        self.scores: list[dict] = []
        self.datasets: list[dict] = []
        self.items: list[dict] = []
        self.flushed = False

    def start_observation(self, **kwargs):
        self.spans.append(kwargs)
        return _FakeSpan()

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def create_dataset(self, **kwargs):
        self.datasets.append(kwargs)

    def create_dataset_item(self, **kwargs):
        self.items.append(kwargs)

    def flush(self) -> None:
        self.flushed = True


def test_langfuse_recorder_records_run_and_score() -> None:
    config = LangfuseClientConfig(
        public_key="pk-lf-YOUR_PUBLIC_KEY",
        secret_key="sk-lf-YOUR_SECRET_KEY",
        host="http://localhost:3100",
    )
    recorder = LangfuseEvaluationRecorder(config)
    fake = _FakeLangfuse()
    recorder._client = fake  # noqa: SLF001 — inject fake for unit test

    run = RunRecord(
        run_id="run-x",
        name="demo",
        input_payload={"q": 1},
        output_payload={"a": 2},
    )
    trace_id = recorder.record_run(run)
    assert trace_id == "trace-abc"
    recorder.record_score(
        ScoreRecord(run_id="run-x", name="faithfulness", value=0.8)
    )
    recorder.ensure_dataset("ds", [{"id": "1", "input": {"q": 1}}])
    recorder.flush()

    assert fake.spans[0]["name"] == "demo"
    assert fake.scores[0]["name"] == "faithfulness"
    assert fake.scores[0]["trace_id"] == "trace-abc"
    assert fake.items[0]["dataset_name"] == "ds"
    assert fake.flushed is True
