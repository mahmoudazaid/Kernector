"""Prediction-only loaders that never open ground-truth files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared.validation.packages import (
    PREDICTION_FORBIDDEN_KEYS,
    PackageValidationError,
    case_id_of,
    case_records,
)


def load_prediction_cases(package_dir: Path) -> list[dict[str, Any]]:
    """Load prediction inputs without reading ground truth.

    Args:
        package_dir (Path): Benchmark package directory containing ``cases.json``.

    Returns:
        list[dict[str, Any]]: Case objects safe for prediction adapters.

    Raises:
        PackageValidationError: If cases contain gold-label fields.
        FileNotFoundError: If ``cases.json`` is missing.
    """
    cases_path = package_dir / "cases.json"
    payload = json.loads(cases_path.read_text(encoding="utf-8"))
    records = case_records(payload)
    for item in records:
        leaked = PREDICTION_FORBIDDEN_KEYS.intersection(item)
        if leaked:
            raise PackageValidationError(
                f"{package_dir.name}:{case_id_of(item)} leaks {sorted(leaked)}"
            )
    return records
