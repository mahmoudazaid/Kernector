# Execution blockers

## A

- Status: `exploratory_partial`
- Blocker: Acceptance blocked: eligible_core=0; drift awaiting reapproval; AskKnowledge workspace run not executed. Exploratory corpus probe completed.
- Missing: approved corpus + ≥30 frozen cases + auth for assemble/ask
- Access: Workspace credentials for seeded ShopNova index
- Issues: #734, #725
- Minimum action: Owner reapproval + GT freeze, then poc/runner.py measured acceptance run

## B

- Status: `blocked`
- Blocker: Graphify-assisted path depends on Graphify integration work
- Missing: Graphify MCP indexing + Kernector adapter
- Access: Graphify account + indexed repos
- Issues: #608
- Minimum action: Complete #608 Graphify integration or mark permanently out of Phase 1 scope

## C

- Status: `blocked`
- Blocker: Graphify-primary same dependency as B
- Missing: Graphify MCP
- Access: Graphify account
- Issues: #608
- Minimum action: Same as B

## D

- Status: `blocked`
- Blocker: oasdiff-only config awaits persisted contract-change architecture
- Missing: oasdiff wiring / contract change ports
- Access: Local oasdiff CLI + OpenAPI revision pairs in evidence packs
- Issues: #738
- Minimum action: Land #738 or provide approved OpenAPI revision fixtures + adapter

## E

- Status: `blocked`
- Blocker: Hybrid AI + oasdiff + cross-source evidence blocked on D + eligible cases
- Missing: #738 + frozen GT + multi-source packs
- Access: Same as A + D
- Issues: #738, #734
- Minimum action: Unblock A and D first

## F

- Status: `documentation_verified`
- Blocker: Hands-on F1–F13 competitor tenants not authorized; matrices are docs research
- Missing: Trial licenses / tenant access per competitor
- Access: F1 Atlassian Cloud+Rovo; F3 itemis; F4 Teamscale; F5 PactFlow; F11 CAST; F12 Xray MCP beta; others as applicable
- Issues: #733, #734
- Minimum action: Obtain authorized trials; do not simulate competitor scores

## G

- Status: `blocked_stub`
- Blocker: External toolchain stub is fail-closed; live Graphify + Claude Code + Jira MCP not recorded
- Missing: External MCP sessions + pinned model/prompt hashes
- Access: Graphify MCP, Claude Code, Jira/Atlassian MCP
- Issues: #734
- Minimum action: Replace stub after indexed repos + same planning snapshot as A

## G+oasdiff

- Status: `blocked`
- Blocker: Depends on G live run + local oasdiff
- Missing: G unblock + oasdiff CLI
- Access: Same as G + OpenAPI pairs
- Issues: #734, #738
- Minimum action: Unblock G then add variant=oasdiff pins

## manual_baseline

- Status: `harness_ready_no_cases`
- Blocker: Manual baseline capture scripts exist; no eligible frozen cases to time
- Missing: eligible_core ≥ 1
- Access: Human analyst time
- Issues: #734
- Minimum action: Capture baselines after GT freeze via runs/manual_baseline/
