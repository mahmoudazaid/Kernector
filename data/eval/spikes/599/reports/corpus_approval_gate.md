# Spike #599 — Final corpus approval gate

**Corpus:** `data/eval/spikes/599/corpus.json`  
**SHA256:** `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a`  
**Baseline:** `backups/corpus.json.20261211T193434Z.pre_transform.bak` (identical to `…T191428Z.bak`)  
**Tickets:** 589  
**Validation report:** PASS (hard=0, medium=0, IP literals outside MicroK8s CIDR=0)  
**Screenshots:** unapproved; regeneration not performed  

---

## 1. Residual audit discrepancy (27 / 25 / 3)

**Evidence source:** `CORPUS_RESIDUAL_AUDIT.md` table (lines 31–55) + reconciliation note.

| Claim | Value | Evidence |
| --- | ---: | --- |
| Headline “PNG tickets with residual…” | **27** | Summary line 23 |
| Table rows listed | **25** | Tickets: SHN-1025, 1026, 1027, 1028, 1036, 1040, 1041, 1044, 1052, 1079, 1080, 347, 348, 559, 562, 563, 564, 662, 681, 717, 887, 893, 898, **901**, **1012** |
| Claimed omitted | **3** | SHN-560, SHN-1013, SHN-1014 |
| Listed ∪ omitted | **28** | Empty intersection; 25+3=28 |
| Arithmetic that equals 27 | **27** | `(listed ∖ {SHN-901}) ∪ omitted` = 24+3 = 27 |

**Finding A — reconciliation note is arithmetically wrong as written.**  
Stating “25 undercount; omitted 3” implies 25+3 without noting that **SHN-901** was already in the table as a soft “via linked bugs” row. Treating 901 as counted only through SHN-1012 in the headline yields 27; treating omitted as purely additive to the full table yields **28**, not 27.

**Finding B — omitted tickets were real residual/PNG cases (baseline).**

| Ticket | Why it belonged | Baseline evidence |
| --- | --- | --- |
| SHN-560 | PNG + IPSec/IP residual | title “View IPSec…”, attachment `Screenshot 2026-08-05 141545.png` |
| SHN-1013 | PNG sibling of SHN-901 panel bugs | attachments include `SHN-901-interfaces-panel-missing-summary.png` + `selenium-screenshot-306.png` (×2 rows) |
| SHN-1014 | same family | `…missing-summary.png` + `selenium-screenshot-309.png` (×2 rows) |

**Finding C — post-transform residual status.**  
Hard telecom residuals: **0**. Medium: **0**. SHA matches validation + `manual_review_required.json`.

**Finding D — audit undercoverage beyond 27/25/3 (informational).**  
Baseline PNG tickets matching the audit’s own residual patterns but **not** in listed∪omitted include at least: SHN-551, SHN-897, SHN-902, SHN-942, SHN-948. These do not reopen the 27/25/3 arithmetic; they show the original audit table was not exhaustive.

---

## 2. Attachment PNG reconciliation (72 refs vs 69 files)

| Metric | Count | Evidence |
| --- | ---: | --- |
| Baseline PNG attachment **rows** | **72** | `attachments[].filename` ending in `.png` |
| Unique `(ticket_id, filename)` pairs | **69** | |
| Files on disk under `attachments/` | **69** | matches manifest entry count |
| Manifest entries | **69** | `attachment_manifest.json` |
| Current corpus PNG rows | **72** | every row resolves to `attachments/{ticket}/{filename}` |
| Missing files for current refs | **0** | |

**Same-ticket duplicate rows (account for 72−69=3):**

| Ticket | Filename | Rows |
| --- | --- | ---: |
| SHN-1012 | `selenium-screenshot-303.png` | 2 |
| SHN-1013 | `selenium-screenshot-306.png` | 2 |
| SHN-1014 | `selenium-screenshot-309.png` | 2 |

**Cross-ticket shared basenames (do not reduce file count; each ticket has its own path):**

- `screenshot-1.png` → SHN-1079, SHN-564  
- `image (19).png` → SHN-1044, SHN-563  
- `SHN-901-…missing-summary.png` (renamed to channels variant) → SHN-1012, SHN-1013, SHN-1014  

**Conclusion:** 72 references = 69 unique on-disk files + 3 duplicate attachment rows. No missing generated files relative to unique corpus pairs. Content-identical copies across tickets exist (15 extra copies beyond 54 unique image digests) but are intentional duplicates / shared scenes, not accounting gaps.

---

## 3. Baseline vs transformed corpus

| Check | Result | Evidence |
| --- | --- | --- |
| Ticket count / order / `source_id` | Preserved | 589; zip alignment OK |
| Field keysets | Preserved | 0 keyset diffs |
| `status` / `resolution` / `priority` / `execution_status` / `test_type` | Preserved | 0 status diffs; status histogram equal |
| `relationships` (incl. dangling targets) | **Identical** | 589/589 equal; dangling SHN-426/547/613/1035/1067 ref counts unchanged (9/2/1/1/1) |
| Attachment authors / `created_at` / row counts | Preserved | 0 meta issues |
| Empty-ish tickets SHN-617, 650–653 | Title scrub only; body fields remain empty | titles domain-renamed; checklists/relationships kept |
| Components | Renamed (expected) | 234× `INVENTORY`→`Inventory`; 16× `sd_wan_network`→`Fulfillment Operations` |
| Labels | 1 rename | SHN-648: `device-details`→`equipment-details` |
| `description` sync | **155 tickets** now have `description == content` after transform (12 newly filled, 143 updated) | Side effect of transform sync; not in original null/description divergence for those rows |
| Hard telecom lexicon | Cleared | BGP/VRF/QoS/IPSec/Zabbix/AWX/MPLS/Aethra/XV8800 → 0 hits |
| MicroK8s CIDR | Preserved | SHN-861 & SHN-862 retain `10.1.0.0/16`, `192.168.0.0/16` |

---

## 4. Business rules, AC, assertions, bugs, metadata

### SHN-721 health math
Preserved in `content`: Good/Fair/Poor states; overall = **worst** warehouse; evaluation order Poor→Fair→Good; per-warehouse Up/Down definitions; **100ms** threshold retained (wording `latency`→`transfer lag`). Counts of Good/Fair/Poor tokens unchanged in `content` (8/8/10).

### SHN-901 scope exclusion
Baseline: `IP Address and Latency removed per scope decision…`  
Current: `Address and Latency columns removed per scope…`  
**IP Address column requirement removed**; scope-exclusion note kept. Interfaces→Channels, GigE/WAN/MPLS examples redesigned to ShopNova channel/role language.

### SHN-347 title≠body contradiction
Preserved in shape: title still partner/session-themed (`Transfer Partners & Sessions`); body remains traffic/Priority Class monitoring (not a peer-table story). Linked epic SHN-340 unchanged.

### Bug behavior / statuses (spot sample)
SHN-1012/1013/1014 remain Cancelled with same resolutions; summary defect language kept (`N of T Up`, `— / T Up`, `0 of T Up`) with Channels framing. SHN-1052 Open; SHN-533 Testing Done.

### Test assertions
Manual steps changed on 17 tickets — terminology only (Fulfillment connection→Service connection, device→equipment, Bandwidth→Throughput). Step counts/ids preserved.  
Linked SHN-901 tests (SHN-995, 1005–1007) keep assertion intent (`up count summary` / `em dash` / `zero of t up`); numeric token diffs are fixture anonymization (e.g. serials → `EQH-87042`, `400`), not assertion rewrites.

### Fixtures (post-transform)
`Cairo-Sort-07`, `EQH-87042`, `CEP-*`, `SN-SortMax` present as approved anonymization targets (0 in telecom baseline → introduced by transform).

---

## 5. Cross-link semantic consistency (not lexicon-only)

| Family | Result |
| --- | --- |
| SHN-901 ↔ SHN-1012/1013/1014 ↔ tests (SHN-994–1011) | All use **Channels** / equipment-channels framing; shared summary tokens (`T Up`, Unknown, 0 of); relationship edges unchanged |
| SHN-893 | Title/body use Transfer Routing / Policy Group / Inventory Monitor; BGP/VRF absent |
| AWX → Job Orchestrator | AWX 20→0; Job Orchestrator present |
| Zabbix → Inventory Monitor | Zabbix 4→0 |

No story/bug/test pair sampled where one side remained telecom while the linked side was ShopNova.

---

## 6. Eval-input exclusion

| Artifact | Outside `corpus.json`? | Embedded in ticket text? |
| --- | --- | --- |
| `domain_glossary.json` | Yes | No |
| `CORPUS_RESIDUAL_AUDIT.md` | Yes | No |
| `manual_review_required.json` | Yes | No |
| `attachment_manifest.json` | Yes | No |
| `corpus_transformation_samples.md` | Yes | No |
| `reports/corpus_validation_report.*` | Yes | No |
| `tools/transform_corpus_shopnova.py` | Yes | No |
| expected/gold answers | N/A in corpus | No matches for `expected_answer` / `gold_answer` |

Transformation mappings, audits, and expected-answer material are **not** evaluation inputs inside `corpus.json`.

---

## 7. Open non-blockers / notes

1. Screenshots remain **unapproved** (`screenshot_approval_status` unapproved; `manual_review_required.screenshots` states do not regenerate).  
2. Residual audit historical undercount/omit math should be read as **Finding A** above; it does not fail current corpus cleanliness.  
3. `description` mirrored from transformed `content` on 155 tickets — structural side effect; confirm acceptable for downstream eval loaders that prefer `content` vs `description`.  
4. No production code or evaluation logic was modified in this gate. No screenshots regenerated.

---

## Gate verdict

Corpus transform validation **PASS**. Attachment 72↔69 reconciled. Residual 27/25/3 reconciled with an explicit arithmetic correction. Preservation and cross-link checks above completed without inventing requirements.

**STOP — requesting final corpus approval** before any screenshot regeneration or eval runs that consume this corpus.
