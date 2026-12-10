"""Evaluation recorder port and in-memory / Langfuse implementations."""

from __future__ import annotations

from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from infrastructure.eval.langfuse.records import RunRecord, ScoreRecord


class EvaluationRecorder(Protocol):
    """PoC-local recorder; not a domain port."""

    def record_run(self, run: RunRecord) -> str:
        """Persist a run; return platform trace/run id."""

    def record_score(self, score: ScoreRecord) -> None:
        """Attach a numeric score to a previously recorded run."""

    def ensure_dataset(
        self,
        name: str,
        items: Sequence[Mapping[str, Any]],
        *,
        description: str | None = None,
    ) -> None:
        """Create or update a named dataset version with items."""

    def flush(self) -> None:
        """Flush pending writes."""


@dataclass
class InMemoryEvaluationRecorder:
    """Deterministic fake recorder for tests and offline dry-runs."""

    runs: MutableMapping[str, RunRecord] = field(default_factory=dict)
    scores: list[ScoreRecord] = field(default_factory=list)
    datasets: MutableMapping[str, list[Mapping[str, Any]]] = field(
        default_factory=dict
    )
    _score_keys: set[tuple[str, str]] = field(default_factory=set, init=False)

    def record_run(self, run: RunRecord) -> str:
        self.runs[run.run_id] = run
        return run.run_id

    def record_score(self, score: ScoreRecord) -> None:
        if score.run_id not in self.runs:
            raise KeyError(f"unknown run_id: {score.run_id}")
        key = (score.run_id, score.name)
        if key in self._score_keys:
            # Idempotent: replace prior score with same name on the run.
            self.scores = [
                s for s in self.scores if (s.run_id, s.name) != key
            ]
        self._score_keys.add(key)
        self.scores.append(score)

    def ensure_dataset(
        self,
        name: str,
        items: Sequence[Mapping[str, Any]],
        *,
        description: str | None = None,
    ) -> None:
        if not name.strip():
            raise ValueError("dataset name must be non-empty")
        self.datasets[name] = [dict(item) for item in items]

    def flush(self) -> None:
        return None


@dataclass(frozen=True, slots=True)
class LangfuseClientConfig:
    """Connection settings for Langfuse Cloud or self-hosted."""

    public_key: str
    secret_key: str
    host: str
    environment: str = "spike-680"

    def __post_init__(self) -> None:
        if not self.public_key.strip() or not self.secret_key.strip():
            raise ValueError("public_key and secret_key are required")
        if not self.host.strip():
            raise ValueError("host is required")


class LangfuseEvaluationRecorder:
    """Adapter that records runs/scores via the Langfuse Python SDK.

    ``langfuse`` is imported lazily so architecture tests and unit tests that
    only exercise :class:`InMemoryEvaluationRecorder` do not need the package.
    """

    def __init__(self, config: LangfuseClientConfig) -> None:
        self._config = config
        self._client: Any | None = None
        self._trace_ids: dict[str, str] = {}

    def _langfuse(self) -> Any:
        if self._client is None:
            from langfuse import Langfuse

            self._client = Langfuse(
                public_key=self._config.public_key,
                secret_key=self._config.secret_key,
                host=self._config.host,
                environment=self._config.environment,
            )
        return self._client

    def record_run(self, run: RunRecord) -> str:
        client = self._langfuse()
        # SDK v5: start_span / update_current_trace patterns vary; use create
        # helpers when available, else start_as_current_observation.
        if hasattr(client, "start_span"):
            span = client.start_span(
                name=run.name,
                input=dict(run.input_payload),
                metadata={**dict(run.metadata), "kernector_run_id": run.run_id},
            )
            span.update(output=dict(run.output_payload))
            trace_id = getattr(span, "trace_id", None) or run.run_id
            if hasattr(span, "end"):
                span.end()
        else:
            trace = client.trace(
                id=run.run_id,
                name=run.name,
                input=dict(run.input_payload),
                output=dict(run.output_payload),
                metadata={**dict(run.metadata), "kernector_run_id": run.run_id},
            )
            trace_id = getattr(trace, "id", None) or run.run_id
        self._trace_ids[run.run_id] = str(trace_id)
        return str(trace_id)

    def record_score(self, score: ScoreRecord) -> None:
        client = self._langfuse()
        trace_id = self._trace_ids.get(score.run_id, score.run_id)
        client.create_score(
            name=score.name,
            value=float(score.value),
            trace_id=trace_id,
            data_type="NUMERIC",
            comment=score.comment,
            score_id=f"{score.run_id}:{score.name}",
        )

    def ensure_dataset(
        self,
        name: str,
        items: Sequence[Mapping[str, Any]],
        *,
        description: str | None = None,
    ) -> None:
        client = self._langfuse()
        if hasattr(client, "create_dataset"):
            try:
                client.create_dataset(name=name, description=description)
            except Exception:
                # Dataset may already exist.
                pass
        for index, item in enumerate(items):
            client.create_dataset_item(
                dataset_name=name,
                input=item.get("input", item),
                expected_output=item.get("expected_output"),
                metadata=item.get("metadata") or {"index": index},
                id=item.get("id"),
            )

    def flush(self) -> None:
        client = self._langfuse()
        if hasattr(client, "flush"):
            client.flush()
