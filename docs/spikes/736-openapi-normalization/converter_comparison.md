# #736 offline converter comparison (2026-12-17)

Network disabled during conversion smoke (`socket.connect` blocked). Validator:
`openapi-spec-validator==0.9.0` (Apache-2.0).

| Candidate | Version | Licence | Offline | Maintenance | Fidelity smoke | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| **spec2openapi** | 0.8.0 | Apache-2.0 | Yes (in-process; path/dict only) | Recent (2026-09) | Converts Swagger 2 → OAS 3.0.3; `x-s2o.lossy=[]` on fixture; validates; maps `collectionFormat`, body→requestBody, `x-nullable`→`nullable`, securitySchemes; no sockets | **Pinned** |
| swagger2openapi | 7.0.8 | BSD-3-Clause | Local files yes | Inactive since 2022 | Not run (Node subprocess; inactive) | Rejected (maintenance / runtime) |
| octri-spec-converter | 0.1.3 | Apache-2.0 | Claims offline | Early 0.1.x; limited wheels | Not required after Python pin | Deferred |
| Prance convert | n/a | MITNFA | **No** (hosted API) | Active parser | Spec transmission | **Rejected** |
| Hosted swagger-converter | n/a | n/a | **No** | n/a | Spec transmission | **Rejected** |

**Pin:** `spec2openapi==0.8.0` + `openapi-spec-validator==0.9.0`.

**Loss policy:** non-empty `x-s2o.lossy` → `NORMALIZATION_LOSS`. Validate
Swagger 2.0 before convert; restore source `operationId`s / drop generated
ids; any remaining non-operationId `assumptions` → `NORMALIZATION_LOSS`
(fail-closed, not warning-only). Never call `load_spec` with remote URLs.
