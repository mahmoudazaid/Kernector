# API contract benchmark v2 (oasdiff)

Genuine OpenAPI before/after pairs for dataset `datasets/openapi/v2`.
v1 labels and specification bytes remain in `datasets/openapi/v1` and
`benchmarks/api_contract/`.

Expected results were determined independently of oasdiff output.
Invalid specifications remain validation-negative and are excluded from
breaking-change accuracy. Consumer impact is recorded separately as
`UNKNOWN` until verified consumer evidence exists.

Diagnostic historical oasdiff scores stay diagnostic and are not
acceptance-grade.

Controlled breaking and non-breaking revision pairs derived from the
independently valid `openai_8fc7` specification are recorded separately
from genuine historical pairs. Those controlled specs live under
`datasets/openapi/v2/controlled/`.

This directory is not a completed benchmark.

t170u independently re-read CreateCompletionRequest YAML. Removing the
required list while keeping the model property is non-breaking for
existing clients. Controlled draft split is 3 breaking / 5 non-breaking.
Labels remain draft. Eligible freeze count is 0.
