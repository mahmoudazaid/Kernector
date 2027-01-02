# Draft ADR 0021 amendment: engine severity is not API compatibility

Status: **draft for owner approval**. Production mapper semantics are unchanged.

## Problem

Public pair `openai-a27cad2f-d9c3021a` independently removes paths and schemas.
oasdiff reports those removals at INFO (`level` 1). ADR 0021 D8 currently maps
INFO-only completed findings with matching opaque surfaces to `non_breaking`.
The mapped diagnostic result is therefore non-breaking while the independent
compatibility label is breaking.

## Requested decision

Amend D8 so that compatibility classification is not inferred from engine
severity alone. Path, schema, and parameter removals would require an explicit
compatibility rule, independent of INFO/WARN/ERR.

Until the owner approves an amendment, the Accepted mapping remains:

- ERR ⇒ breaking
- WARN without ERR ⇒ unknown + unconfirmed_change
- INFO-only with matching opaque surfaces ⇒ non_breaking

Do not change `infrastructure/contract_change/classify.py` before that approval.
