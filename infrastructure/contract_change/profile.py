"""Pinned comparison profile for the production oasdiff adapter (ADR 0021).

``comparison_profile_id`` names the immutable bundle of:

- engine pin ``oasdiff`` 1.44.0, image digest
  ``sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456``
- mapping rules ``mapper.v1`` (ADR 0021 precedence, D4–D6)
- opaque-surface rules ``opaque.v1`` (shared-element residual compare)
- normalizer contract from #736 (``normalizer.v1``)
- coverage matrix ``opaque_unreported.v1`` (absent keyword×location → unknown)
"""

from __future__ import annotations

from domain.contract_change.revisions import ComparisonProfileMetadata

ENGINE_NAME = "oasdiff"
ENGINE_VERSION = "1.44.0"
APPROVED_DIGEST = (
    "sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456"
)
IMAGE_REF = f"tufin/oasdiff@{APPROVED_DIGEST}"
MAPPER_VERSION = "mapper.v1"
OPAQUE_VERSION = "opaque.v1"
NORMALIZER_VERSION = "normalizer.v1"
COVERAGE_MATRIX_ID = "opaque_unreported.v1"
COMPARISON_PROFILE_ID = (
    f"{ENGINE_NAME}@{ENGINE_VERSION}+{MAPPER_VERSION}+{OPAQUE_VERSION}"
    f"+{NORMALIZER_VERSION}+{COVERAGE_MATRIX_ID}"
)

PRODUCTION_PROFILE = ComparisonProfileMetadata(
    comparison_profile_id=COMPARISON_PROFILE_ID,
    engine_name=ENGINE_NAME,
    engine_version=ENGINE_VERSION,
    image_digest=APPROVED_DIGEST,
    mapper_version=MAPPER_VERSION,
    normalizer_version=NORMALIZER_VERSION,
    coverage_matrix_id=COVERAGE_MATRIX_ID,
)
