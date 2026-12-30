# API contract benchmark (oasdiff)

Reusable OpenAPI change-evaluation labels for dataset `datasets/openapi/v1`.
API inputs do not require a Git repository.

`v1/ground_truth.json` preserves the #733 single-author historical labels.
Root `ground_truth.json` adds identity no-change pairs and controlled
mutations of authorized private specs. Private spec bodies stay gitignored.

Expected results were determined independently of oasdiff output.
Historical public revision pairs are distinct from controlled mutations.

## OpenAPI validation

YAML parsing is not OpenAPI compliance. Each stored public specification is
checked with the version-aware `openapi_spec_validator` after a separate
`yaml.safe_load` parse. Results are reconciled to the #733 diagnosis by
matching SHA-256 hashes.

Independent validation records 2 valid specifications and 7 invalid
specifications. Invalid specifications remain validation-negative cases.
Pairs that include an invalid specification are excluded from
breaking-change accuracy scoring. Original specification bytes were not
modified, and validation was not weakened.

## Controlled-change applicability

#733 recorded 38 candidate scenarios, 28 executed scenarios, and 10
`NOT_APPLICABLE` scenarios. Scenario-level records are in
`applicability.json`, recovered from the existing #733 artifact rather than
inferred from aggregate counts. Historical execution results are preserved
separately in `historical_execution.json`.

`NOT_APPLICABLE` scenarios are excluded from accuracy denominators.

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
