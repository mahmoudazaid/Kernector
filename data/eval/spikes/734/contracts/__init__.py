"""#734 evaluation contracts (dataset, GT, scoring)."""

from contracts.dataset import (
    DRIFT_STATUS,
    EXPECTED_OBSERVED_SHA256,
    PRIVATE_DATASET_ENV,
    DatasetFingerprint,
    DatasetIntegrityError,
    ShopNovaDataset,
    dataset_fingerprint,
    load_shopnova_v1,
    require_approved_corpus,
    resolve_dataset_root,
)
from contracts.evaluation_modes import (
    EvaluationMode,
    EvaluationModeError,
    ModeGateResult,
    assert_modes_not_mixed,
    evaluate_acceptance_readiness,
    evaluate_exploratory_readiness,
    tag_result,
)

__all__ = [
    "DRIFT_STATUS",
    "EXPECTED_OBSERVED_SHA256",
    "PRIVATE_DATASET_ENV",
    "DatasetFingerprint",
    "DatasetIntegrityError",
    "ShopNovaDataset",
    "dataset_fingerprint",
    "load_shopnova_v1",
    "require_approved_corpus",
    "resolve_dataset_root",
    "EvaluationMode",
    "EvaluationModeError",
    "ModeGateResult",
    "assert_modes_not_mixed",
    "evaluate_acceptance_readiness",
    "evaluate_exploratory_readiness",
    "tag_result",
]
