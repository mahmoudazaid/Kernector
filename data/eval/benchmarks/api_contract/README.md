# API contract benchmark (oasdiff)

Reusable OpenAPI change-evaluation labels for dataset `datasets/openapi/v1`.
API inputs do not require a Git repository.

`v1/ground_truth.json` preserves the #733 single-author historical labels.
Root `ground_truth.json` adds identity no-change pairs and controlled
mutations of authorized private specs. Private spec bodies stay gitignored.

Expected results were determined independently of oasdiff output.
Historical public revision pairs are distinct from controlled mutations.

Covered scenario classes:

- Endpoint removal
- Required parameter addition
- Parameter removal
- Response schema changes
- Authentication requirements
- Enum restrictions
- Backward-compatible additions
- Documentation-only changes
- No-change cases

`dual_reviewed` and `acceptance_grade` remain `false`.
This is not a completed acceptance benchmark.
