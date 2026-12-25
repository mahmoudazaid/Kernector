"""Prediction-only loaders that never open label files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared.validation.packages import case_records
from shared.validation.prediction_schema import (
    assert_prediction_record_safe,
    project_prediction_record,
    workload_id_for,
)


def load_prediction_cases(
    package_dir: Path, *, evaluation_mode: str = "acceptance"
) -> list[dict[str, Any]]:
    """Load prediction inputs without reading label files.

    Args:
        package_dir (Path): Benchmark package directory containing ``cases.json``.
        evaluation_mode (str): ``acceptance`` or ``exploratory``. Keyword-only.
            Defaults to ``acceptance`` so current-content snapshots fail closed.

    Returns:
        list[dict[str, Any]]: Case objects safe for prediction adapters.

    Raises:
        PackageValidationError: If cases contain gold-label fields, the snapshot
            origin is invalid for the evaluation mode, or the mode is unknown.
        FileNotFoundError: If ``cases.json`` is missing.
    """
    cases_path = package_dir / "cases.json"
    payload = json.loads(cases_path.read_text(encoding="utf-8"))
    records = case_records(payload)
    workload = workload_id_for(package_dir)
    projected: list[dict[str, Any]] = []
    for item in records:
        assert_prediction_record_safe(
            item,
            workload=workload,
            package_name=package_dir.name,
            evaluation_mode=evaluation_mode,
        )
        projected.append(project_prediction_record(item, workload=workload))
    return projected
