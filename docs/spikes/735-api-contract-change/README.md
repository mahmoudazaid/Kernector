# Spike — #735 API contract change / oasdiff PoC

Spike-only evaluation of oasdiff as the first adapter candidate behind
`ContractChangeSource` (ADR 0021). **Not** a production adapter.

## Layout

| Path | Role |
| --- | --- |
| `PROTOCOL.md` | Frozen methodology + gates |
| `cases.json` | ≥50 labelled cases + fixture hashes |
| `fixtures/` | Baseline/candidate OpenAPI pairs |
| `scripts/generate_fixtures.py` | Deterministic fixture generator |
| `poc/poc_core.py` | Approved digest, precheck, `$ref` bundling, label-blind mapper |
| `poc/run_poc.py` | Hardened offline Docker runner |
| `poc/validate_evidence.py` | Recount / recompute / enforce gates |
| `evidence/` | Per-case stdout/stderr/exit + gate report |

## Commands

```bash
python3 scripts/generate_fixtures.py
python3 poc/run_poc.py
python3 poc/validate_evidence.py
```

Pytest collectors under `test/spikes/735_api_contract_change/` assert PROTOCOL
minima and production boundary (no spike imports from domain/application).
