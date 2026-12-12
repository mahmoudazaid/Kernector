# Software Delivery pack

Optional executable pack for Software Delivery workflows. Composition reaches
this pack only through [`registration.py`](registration.py).

## Layout

| Location | Responsibility |
| --- | --- |
| `tools/` | Real tool adapters (`tools/<name>.py`), registered from `build_tools` |
| `test_files/` | Pure Robot Framework / Gherkin parser for the test file preview (#396), Xray key write-back (`writeback.py`, #399), and pull-from-Jira conversion/targeting/apply (`from_xray.py`, `pull_*.py`, #400) |
| Pack root | Shared contracts, errors, export limits, chat intent, registration |

The scaffolding risk, test-generation, and Markdown-export tools were retired
(#285), and their deterministic orchestration chain was removed (#365).
`build_tools` registers real tools under `tools/` when collaborators are
wired. Drive export (`software_delivery.export_test_cases_google_drive`, #197)
registers when composition supplies both the #305 Markdown render adapter and a
Google Drive `ArtifactUploader` (Hub OAuth client settings required; destination
folder is chosen in the Test Design UI). The export carries the selected titles
plus each available case: Cucumber as one fenced feature file (shared Feature and
Background) and Manual as numbered Preconditions, Steps, and Expected result.
Tests that need more detail from the ticket are listed by title only. `chat_model` is optional while only
deterministic tools are registered.

## Google Drive export (#197)

Titles-only POC: tool args are `document_title`, `titles[]`, required
`folder_id`, and optional `file_name`. Composition maps titles through
`application.markdown` and uploads via Hub-user OAuth (`drive.file` preflight).
The folder is selected in the Test Design export dialog — never returned in
tool JSON or public errors. Wireframe:
[`docs/wireframes/export-test-cases-google-drive.html`](../../docs/wireframes/export-test-cases-google-drive.html).

## Xray test creation (#199)

| Tool | Arguments | Result |
| --- | --- | --- |
| `software_delivery.create_xray_tests` | `draft_id` (required), `link_source_issue` (default `true`) | `created_keys[]`, `created_count`, `failed_count` |

The tool loads the Test Design draft and turns each available case of a
selected candidate into one Xray test. Manual cases become Manual tests with
one step per action; the expected result goes on the last step. Cucumber cases
become Cucumber tests with Gherkin steps (shared Background first, scenario
headers removed). When `link_source_issue` is true and the draft came from a
Jira issue, each test is linked to that issue with `XRAY_LINK_TYPE`.

The pack only uses `XrayTestImporter` and neutral models from
`domain/test_management/xray.py`. It never sees Jira custom field ids.
Process `XRAY_DEPLOYMENT` enables Xray (and loads Cloud client credentials
when set to `cloud`). The workspace Hub Jira edition selects the importer
(#569):

| Hub edition | API used | Schema discovery |
| --- | --- | --- |
| Cloud | `POST /api/v2/authenticate` (`XRAY_CLIENT_ID` / `XRAY_CLIENT_SECRET`), then the GraphQL `createTest` mutation at `/api/v2/graphql`. Process `XRAY_JIRA_CLOUD_ID` must match the workspace Cloud `cloud_id`. | `getProjectSettings(projectIdOrKey)` test types by `kind` (`Steps`, `Gherkin`) |
| Data Center | Jira `POST /rest/api/2/issue` with the Hub workspace base URL and vault bearer (not process `JIRA_DC_*`) | Paged `GET /rest/api/2/issue/createmeta/{project}/issuetypes[/{id}]`, finding the Xray fields by custom type key: `com.xpandit.plugins.xray:test-type-custom-field`, `…:manual-test-steps-custom-field`, `…:automated-test-type-custom-field`, `…:steps-editor-custom-field` |

The discovered schema is cached per deployment, base URL, and project. On
`server`, any other required field without a Jira default (components, fix
versions, labels, project-specific custom fields) is filled with no
configuration. Kernector first copies the value from the draft's source Jira
issue, keeping it only if it matches the field's allowed values. If the field
has exactly one allowed value, it uses that. If a field still has no value,
nothing is created and the tool error names the field. Kernector never guesses
a value.

**Duplicates and retries.** Tests are created one at a time with no dedupe
key, so running the tool twice creates a second set. A test Xray rejects
(HTTP 400, GraphQL errors, missing test type) is counted in `failed_count` and
the batch continues. Any other failure stops the batch: if nothing was created
yet the call fails; otherwise the remaining tests are counted as failed and the
created keys are returned. The only retry is one schema rediscovery when the
first create is rejected with a cached schema and nothing has been created.
Approval confirms one call. It is not idempotency.

**Chat.** The tool needs human approval (`ToolApprovalPolicy`). A clear request
such as "create xray tests" with a draft that has generated cases runs the
agent with fixed `{draft_id}` arguments. The approval card shows the project key
and test count, and the receipt lists the created keys.

**MCP.** The same tool class is contributed through `build_mcp_tools` when
Xray is configured and it is on the calling profile's allowlist (Admin UI
`/settings/mcp` or `PUT /api/v1/admin/mcp/profiles/{id}/allowlist`). Every call
goes through the generic MCP approval gate
([ADR 0010](../../docs/adr/0010-mcp-side-effect-tools-shared-registry-hitl.md)).
Clients without elicitation get `approval_required`, and nothing is created.

**Test Design page.** On the Test steps step, **Create in Xray** sits next to
Export to Google Drive when Xray is configured. Its confirm dialog is the
approval: it shows the project, the test count, and the Jira story the tests
link to. `GET /api/v1/test-design/drafts/{draft_id}/export/xray` reports
availability and the keys already created from the draft;
`POST` the same path with `{expected_version}` runs the same tool. Created keys
are stored per draft on every path (page, chat, and MCP), so the dialog warns
"Already created …" before a repeat run. Xray rejections (such as required fields Kernector could not fill) return
502 `xray_export_failed` with a safe detail.

## Test file scenario preview (#396)

| Tool | Arguments | Result |
| --- | --- | --- |
| `software_delivery.preview_test_file_scenarios` | `files[]` of `{path, content}` (1 to 20; `path` ends in `.robot` or `.feature`) | `files[]` of parsed scenario specs, `scenario_count` |

A read-only, pure parser ([`test_files/`](test_files/)). The caller sends each
file's workspace-relative path and full text. Kernector never reads the disk,
never scans a workspace, and makes no Jira or Xray calls; creating tests from
the result is #397 (below). The tool is registered whenever the pack is enabled, on
chat (`InvokeTool`) and on MCP (grant it on the profile allowlist), and
needs no approval. Its description tells client agents when to pick it (for
example "what will go to Xray from this feature?") and to read the open or
mentioned file themselves, so users need not name the tool or the path. MCP
clients also get the `preview_xray_scenarios` prompt (in VS Code,
`/mcp.kernector.preview_xray_scenarios`), with an optional `file` argument that
defaults to the file open in the editor. The ticket's "faked Jira/Xray client" criterion does not
apply: the tool takes no client, and the MCP tests run with no Xray
configuration to prove it.

**Limits.** At most 20 files, 512-character paths, 256 KiB per file and
1 MiB in total (UTF-8 bytes), all checked before anything is parsed, and 500
scenarios per call. Errors are `validation_error` with a fixed message
`path:line: reason`; the path is stripped of control characters and long
paths keep only their last 117 characters after `...`. No file content is
echoed.

**Robot Framework.** Only `*** Test Cases ***` entries whose name starts with
`Scenario:` become scenarios; other test cases are skipped. Space (two or
more), tab and pipe separators are supported. Body rows starting with
`Given`, `When`, `Then`, `And` or `But` are steps, with the remaining cells
kept verbatim as arguments; `...` continues the previous step or `[Tags]`.
Tags come from `[Tags]` (multiple rows allowed), `Default Tags` and
`Test Tags` / `Force Tags`. As in Robot, a test with its own `[Tags]` does
not inherit the `Default Tags` plain tags, but a story key there still
applies. An empty scenario name or a `...` with nothing to
continue is rejected.

**Gherkin.** One `Feature:` per file, an optional `Background:` before the
first scenario, `Scenario:` / `Example:`, and `Scenario Outline:` /
`Scenario Template:` with one or more `Examples:` / `Scenarios:` blocks (each
with its own tags, a header row and at least one data row). Steps carry an
optional data table or doc string (`"""` or ```` ``` ````, with media type);
doc-string lines are kept verbatim, including lines that look like comments,
tags, tables or keywords. Outline placeholders stay as written: one outline is
one scenario spec, and Examples rows are not expanded. Rejected with file and
line: `Rule:`, a non-English `# language:`, a second `Feature:` or
`Background:`, a Background after a scenario, steps or tables with nothing to
attach to, unclosed doc strings, rows of different widths, Examples outside an
outline, an outline without Examples, and tags not followed by a Feature,
scenario or Examples.

**Combination rule.** The spec of each scenario is the Background steps
(once, in `background`), then the scenario's own steps, then its Examples
blocks. Consumers (#397) prepend the Background when building a test.

**Tag roles.** With the defaults below:

| Tag | Robot | Gherkin | Role |
| --- | --- | --- | --- |
| Xray test key | `XRay ABC-1`, `XRay:ABC-1`, `XRay=ABC-1` | `@XRay:ABC-1`, `@XRay=ABC-1` | `xray_key` (scenario only) |
| Story key | `Story ABC-1`, `Story:ABC-1`, `Story=ABC-1` | `@Story:ABC-1`, `@Story=ABC-1` | `story_key` |
| Bare key | `ABC-1` | `@ABC-1` | story candidate |
| Manual marker | `manual`, `scaffold` | `@manual`, `@scaffold` | plain; sets `kind: manual` |
| Anything else | `smoke`, `env:prod` | `@smoke`, `@env:prod` | plain, kept whole |

A composite is split only when one side is a configured marker (any case) and
the other an issue key. Every token on a Gherkin tag line must start with `@`,
so `@XRay ABC-1` is rejected; `@XRay @ABC-1` is a plain tag plus a candidate.
There is no Bug role: `@Bug:ABC-9` is plain.

**Scope and precedence.** Feature tags and Robot `Default`/`Test Tags` are
file scope (`inherited`); scenario tags are `local`. The scenario's
`story_key` is its local story key, else the file's explicit story key, else
the file's only bare key; with two or more bare file keys the file story is
`null` and all keys are listed in `story_candidates`. A Gherkin Feature title
bracket (`Feature: [ABC-1] Login`) is used only when the file has no story
key and no candidates. `xray_key` comes only from scenario tags; a file-level
Xray key, or two different Xray or story keys in one scope, is an error.
`effective_plain` is the inherited plus local plain tags; `kind` is `manual`
when any of them is a manual tag, otherwise `cucumber`.

**Configuration.** `XRAY_TEST_TAG` (default `XRay`), `XRAY_STORY_TAG`
(default `Story`) and `XRAY_MANUAL_TAGS` (comma-separated, default
`manual,scaffold`). They load even without `XRAY_DEPLOYMENT`. Each name is
one token without whitespace or `@ : = | ,`, must not look like an issue key,
and names may not collide (case-insensitive).

## Xray tests from test files (#397)

| Tool | Arguments | Result |
| --- | --- | --- |
| `software_delivery.create_xray_tests_from_files` | `files[]` of `{path, content}` (same limits as the preview), `dry_run` (default `false`) | `results[]` (`path`, `line`, `summary`, `status`, `key`, `candidate_keys`, `story_key`, `reason`), `created` (`path::scenario` → key), `dry_run`, `counts`, `stopped`, `stop_reason` |

Creates an Xray test for each scenario without an Xray key tag and links it to
its story. Registered on chat and MCP only when `XRAY_DEPLOYMENT` is
configured; **every call needs approval, including `dry_run`**. The approval
prompt shows the destination (`Jira project QA on jira.example.com`, or
`Jira project QA (Xray Cloud)`), the number of untagged scenarios and up to 10
of them as `file:line · summary` (file name only), each cut to 120 characters,
plus `+N more`. A `dry_run` call is titled "Dry run: plan Xray tests from
files" and says nothing is created. Steps and other file content are never
shown. The result repeats the destination.

Tests always go to `XRAY_PROJECT_KEY`; the story can live in another project.
The read-only `software_delivery.xray_target` tool (no arguments, no approval)
reports that destination and what its project supports, after checking the
project through schema discovery, so the user can confirm it before creating.
To use another project, change `XRAY_PROJECT_KEY` and restart the server.

**Two phases.** The plan phase parses the files, makes every Jira read the
matcher needs (one batched issue lookup, then the tests linked to each story),
matches and builds specs. `dry_run` returns this plan (`WOULD_CREATE` instead of
`CREATED`). The write phase then creates the planned tests one at a time, in
file and line order.

**Statuses.** `CREATED`, `WOULD_CREATE`, `EXISTS_UNTAGGED` (an existing test
was found; tag the file with `key`), `AMBIGUOUS` (several candidates in
`candidate_keys`, or the same story and summary twice in one run), `NO_STORY`
(no story key, story not found, or not one of `XRAY_STORY_ISSUE_TYPES`) and
`ERROR` with a `reason` code.

**Matching** ([`test_files/matching.py`](test_files/matching.py), shared with
#398). A scenario's identity is `path::summary`; a repeated identity, or a
repeated path, is a validation error before any call. A bare key on the
scenario that resolves to a Test is used as that test (`EXISTS_UNTAGGED`)
unless another scenario already claims it. Otherwise the story (local story
key, then the first bare key for Robot; the scenario's `story_key` for Gherkin)
must resolve to an issue whose type name or id is in `XRAY_STORY_ISSUE_TYPES`
and is not a Test. Among the tests linked to the story, only an exact summary
match counts; keys tagged elsewhere in the files, or matched or planned earlier
in the run, are never reused. Steps are never compared.

**Fail closed.** Only Server/DC answers "not found" (HTTP 404). Xray Cloud
looks issues up through `getTests` and `getCoverableIssues` JQL searches, in
chunks of 50 keys and pages of 100, at most 20 pages; a key neither returns is
**unresolved** (`ERROR`), never missing. A chunk refused with GraphQL errors is
split in half until the refused keys are isolated, at most 50 splits per call;
keys still in a refused chunk stay unresolved. Incomplete or malformed pages
raise.

**Specs.** The Background is prepended. Manual tests turn `Given`/`When` (and
the `And`/`But` after them) into actions and `Then` (and its `And`/`But`)
into the expected result; a `Then` before any action is
`assertion_without_action`, and a manual outline is
`manual_outline_unsupported`. Cucumber tests keep the steps, data tables and
doc strings with their line, and outlines keep their Examples. Each spec sets
the story as both source and link issue and `XRAY_DEFAULT_COMPONENT` when set.
A project that cannot create the spec as built (manual, Cucumber, outline or
link) gets an `ERROR`; nothing is downgraded.

**Write stop rules.** A definite rejection (`rejected`, `required_fields`)
continues with the next scenario. An outcome that may have written a test
(`outcome_unknown`), a later auth failure (`auth_failed`) or an unconfirmed
link or outline (`link_not_confirmed`, `outline_not_confirmed`, key kept in
`created`) stops the run: the remaining scenarios are `not_attempted`, and
earlier results and keys are kept. An auth failure before anything was created
fails the call.

## Updating Xray tests from test files (#398)

| Tool | Arguments | Result |
| --- | --- | --- |
| `software_delivery.update_xray_tests_from_files` | `files[]` of `{path, content}` (same limits as the preview), `dry_run` (default `false`) | `results[]` (`path`, `line`, `summary`, `status`, `key`, `candidate_keys`, `story_key`, `story_problem`, `changes`, `reason`), `dry_run`, `counts`, `stopped`, `stop_reason` |

Updates the existing Xray test of each scenario so it matches the file; it
never creates, deletes or edits the files themselves. It is registered with the
#397 tool and uses the same configuration, destination and approval rules:
**every call needs approval, including `dry_run`**. The prompt shows the
destination and up to 10 scenarios as `file:line · summary`, never steps, and
warns that a test switched between Manual and Cucumber loses its previous
steps or Gherkin, and that a new or edited step has no Xray Data.

**Statuses.** A real run reports `UPDATED`, `SKIPPED` (the test already matches)
or `ERROR` with a `reason`. A dry run reports `WOULD_UPDATE` in place of
`UPDATED`. `changes` names what is (or would be) sent: `summary`, `test_type`,
`scenario_type`, `steps`, `gherkin`, `component`, `story_link`. A claimed key
is an `ERROR`, never `SKIPPED`.

**Matching** ([`test_files/matching.py`](test_files/matching.py)), in order:
the Xray key tag, then a bare key that resolves to a Test, then the one test
linked to the scenario's story with the same summary. Explicit claims (tags and
bare Test keys) are collected across all files first; a key claimed by two
scenarios is `test_key_claimed` for both, and summary matching never offers a
claimed key. A tag or bare key that is missing (`issue_not_found`), unresolved
(`issue_unresolved`) or not a Test (`not_a_test`) is an `ERROR` with no
fallback. Two scenarios with the same `path::summary` are rejected before any
call, tagged or not. The story is resolved for every match (the bare Test key is
never taken as the Robot story). For a tag or bare-key match, a story problem
is reported in `story_problem` and only the link is skipped; the summary match
needs the story, so there it is an `ERROR`.

**Diff** ([`test_files/xray_diff.py`](test_files/xray_diff.py)). Only changed
members are sent. The summary is compared exactly, so a renamed test that was
matched by key is renamed. Manual steps compare action and expected result;
Xray Data is not compared. When steps are rewritten, they are aligned with the
existing steps by action and expected result (`difflib.SequenceMatcher`), so an
unchanged step keeps its Data even when steps are added or removed around it;
a new or edited step is written without Data. Gherkin is compared after normalizing line endings and trailing whitespace.
Scenario versus Scenario Outline is its own change. A Manual and Cucumber
switch sends the complete new definition, and the adapter clears the old one.
The component (`XRAY_DEFAULT_COMPONENT`) and the story link (`XRAY_LINK_TYPE`,
outward from the test) are only added; nothing is removed, and a link of
another type or direction does not count.

**Checked before any write** (`ERROR`, nothing sent): `other_project` (the
matched test is not in `XRAY_PROJECT_KEY`; the project is read with the test
details, and the Server/DC adapter checks it again before its `PUT`),
`unsupported_test_type`
(neither Manual nor Cucumber), `jira_fields_unsupported`, `field_not_editable`,
`component_not_allowed`, `link_type_unavailable`, `details_missing`,
`details_unreadable`, and `type_change_drops_preconditions`, because Xray drops
preconditions when the test type changes.

**Server/DC** reads each test with `GET /issue/{key}?expand=schema,editmeta` and
treats a change as editable only when editmeta offers the needed operation
(`set`, or `add` for components and links). It sends one `PUT /issue/{key}`
with just the changed fields; Jira screens and permissions apply. A type switch
is read back to confirm the old definition is gone (`not_confirmed`).

**Xray Cloud limit.** Xray Cloud's GraphQL API has no mutation for Jira fields
or issue links, so with the configured Xray-only credentials this adapter
changes only the test type, steps and Gherkin. A summary, component or story
link change is `jira_fields_unsupported`. This is a limit of this adapter's
credentials, not of Jira Cloud. Steps are replaced with `removeAllTestSteps`
and `addTestStep`; Gherkin with `updateGherkinTestDefinition`. A type switch
clears the old definition, calls `updateTestType`, writes the new one and reads
it back. Outline changes are read back too.

**Write stop rules.** A rejection (`rejected`, nothing written) continues with
the next scenario. An auth failure before any update fails the call; after one
it is `auth_failed`. An outcome that may have written (`outcome_unknown`), a
partly applied Cloud sequence (`partially_applied`) or a write that did not
read back (`not_confirmed`) stops the run, and the remaining scenarios are
`not_attempted`.

## Writing Xray keys back into test files (#399)

| Tool | Arguments | Result |
| --- | --- | --- |
| `software_delivery.write_xray_keys_to_files` | `files[]` of `{path, content}` (same limits as the preview), `keys` (`path::scenario` → Xray key, at most 500) | `files[]` (`path`, `changed`, `content`, `diff`), `results[]` (`path`, `line`, `summary`, `key`, `previous_key`, `status`), `counts` |

Tags each mapped scenario with its Xray key so the next #397/#398 sync finds
the test by key. The tool is pure: it returns the full new text and a unified
diff (`a/<path>` / `b/<path>`, with `\ No newline at end of file` where it
applies) for the caller to apply; it never reads or writes files or
repositories and never calls Jira/Xray. It is registered on chat and MCP
whenever the pack is enabled (on MCP, grant it on the profile allowlist),
needs no approval, and writes the marker from
`XRAY_TEST_TAG`: `@<marker>:<KEY>` in Gherkin and `<marker> <KEY>` in Robot.

`keys` comes from the #397 result: the `created` map holds only `CREATED`
entries, so `EXISTS_UNTAGGED` keys are built from `results` as
`path::summary`. Unmapped scenarios and files are returned unchanged. A second
call with the same input changes nothing (`UNCHANGED`).

**Statuses.** `TAGGED` (no Xray key before), `REPLACED` (another key before;
`previous_key` is the key the parser read, the first marker), `NORMALIZED` (the
key was already right but the text changed, for example a non-canonical
`XRay=KEY` form, a duplicate marker or a bare copy of the key) and `UNCHANGED`.

**What changes.** Only Xray markers in any #396 form and bare copies of the
assigned key are removed; one canonical marker takes the place of the first
old marker, else of the first bare copy, else goes last. Every other tag keeps
its order; line endings, a BOM and a missing final newline are kept.

- *Gherkin*: tag lines above the scenario are rewritten in place, joined with
  one space, and a line left empty is dropped. With no tag line, a new line
  with the header's indent is inserted above the header. Comments are only
  standalone lines; a tag line carrying a `#` token is never edited, and one
  holding an Xray marker is rejected (`commented tag line`).
- *Robot*: all `[Tags]` and continuation rows are merged into the first row
  with four-space separators, and each removed row's comment stays on its line.
  With no `[Tags]`, a row is inserted after the header using the body indent
  (four spaces when the body is empty) and a copy of `Default Tags`, because
  Robot ignores `Default Tags` for a test with its own `[Tags]`. Pipe-format
  rows are rejected.

**Rejected before anything is returned** (validation error naming the file and
line): an unknown path or scenario, a malformed key, a repeated path or
`path::summary`, two scenarios owning the same key after the mapping is
applied (an existing marker moved to another scenario in the same call is
allowed), a key that is already a story key or bare key elsewhere, and a
rewrite that would change another tag role of the scenario (story, kind,
manual or plain tags, Robot story choice). A result over
`MAX_XRAY_KEY_WRITEBACK_RESULT_BYTES` (2 MiB) fails with `send fewer files`;
nothing is truncated and there is no partial result.

**Chat limit.** On chat the result only feeds the agent; HTTP exposes
`result_chars`, not the text. Use MCP to apply the edits from a client.

## Pulling Xray tests into test files (#400)

| Tool | Arguments | Result |
| --- | --- | --- |
| `software_delivery.pull_xray_tests_to_files` | Mutually exclusive `story_key` or `project=true`; optional `component` (project only: omitted → `XRAY_DEFAULT_COMPONENT`, `null` → no filter); `files[]` (may be empty); `formats` (`robot` and/or `feature`, default `robot`); optional `new_file_name_template` / `new_file_paths` (story→path); `dry_run` | `scope`, `counts`, `results[]` (per test×format status), `files[]` (content+diff when not dry_run) |

Reads Jira/Xray and returns scenario additions, tag back-fills, or new suite/feature
files for the caller to apply. Never writes Jira or disk. Requires HITL approval;
approval hints list inventory paths and any `new_file_paths` overrides. Prefer an
existing story-tagged file in `files` (`ADD` / `BACKFILL_TAG`); only invent a new
path when none matches. New-file names are suggestions from
`XRAY_NEW_FILE_NAME_TEMPLATE` (overridable per call) or `new_file_paths`.
`dry_run` runs the same resolution and only omits `files` content/diffs
(`WOULD_*` statuses).

Known XRay keys already present anywhere in `files` are skipped globally (all
requested formats) before detail reads. Parent stories must match
`XRAY_LINK_TYPE` + `XRAY_LINK_DIRECTION` and `XRAY_STORY_ISSUE_TYPES`. Epic
metadata from `story_naming_context` treats absent vs failed as distinct.

Registered on chat and MCP with the other Xray file tools when
`XRAY_DEPLOYMENT` is configured (allowlist on MCP).

## Chat-time routing (#312)

Composition injects `WorkflowSignal` probes (see
`composition/chat/workflow_signals.py`) into pack-neutral `TurnRouter`:

| Workflow | Recognized | Ready | Incomplete (clarify, never RAG) |
| --- | --- | --- | --- |
| Test Design | Command phrases (`design tests`, `test design`, …); docs/topical mentions without an Issue locator excluded | Exactly one GitHub Issue locator | Leading command without Issue (#304) |
| Drive export | Clear or partial export/Drive language (docs/prose mentions excluded) | Clear “export … Drive” **and** draft with selected titles **and** agent loop on | Partial phrase (#310); missing titles; agent loop off (`tool_unavailable`) |
| Xray export | Create/export/push/send/upload/publish plus “Xray” (docs/prose mentions excluded) | Draft with generated cases **and** Xray configured with the agent loop on | No generated cases (`missing_fields`); Xray not wired (`tool_unavailable`) |

Handoff/`Start Test Design` actions are built **after** a ready `tool_workflow`
decision — not as a presentation pre-ask gate.

`select_chat_intent` remains for legacy registration typing; live chat routing
uses WorkflowSignals. Only General chat (`AskRequest.prompt_key is None`) is
eligible for the router; selected task prompts always stay on grounded RAG.

## Test Design workflow (#293 / #300)

Pack-local interactive workflow under `test_design/` — **not** a registered
agent `Tool`. Create starts from a **live GitHub Issue** (`source_locator`),
not catalog RAG. Evidence is a single `SourceDocument` from the connector
reader; the pack suggests test candidates, persists a workspace-scoped draft,
and confirms coverage selection (`status: ready`) with per-candidate
`manual` / `cucumber` chosen on the same Coverage step. Next then generates
grounded detailed cases (`status: case_editing`) for edit/save via CAS.
Cucumber drafts share one
`cucumber_feature` + `cucumber_background`; each case stores Scenario-only
`gherkin`. Manual cases store independent Preconditions, Steps (action
strings), and Expected Result — Kernector is the source of truth; destination
sync (Xray, AssertThat, Drive, etc.) is an outbound adapter responsibility.
The Cases UI packages Cucumber (one Feature), Manual (three numbered lists),
and Needs clarification (`insufficient_evidence`). Confirm on `case_editing`
is a no-op that keeps artifacts. Changing coverage fields demotes to
`coverage_review` and clears generated cases; type-only or artifact edits do
not. Generate re-fetches the Issue and compares `evidence_fingerprint`;
mismatches fail closed without writing. Regeneration is explicit and never
silently overwrites `user_edited` cases unless `overwrite_edited=true`.

| Module | Responsibility |
| --- | --- |
| `test_design/models.py` | `TestCoverageDraft`, `TestCandidate`, `GeneratedTestCase`, allowlists |
| `test_design/suggest_tests.py` | Evidence → suggested candidates → coverage_review draft |
| `test_design/generate_cases.py` | Confirmed draft + evidence → detailed cases |
| `test_design/codec.py` / `repository.py` | Opaque payload codec (schema v4) + repository Protocol |

HTTP routes under `/api/v1/test-design/*` are always mounted; when the pack is
disabled they return `test_design_unavailable` without importing this pack.
Endpoints: create/get/patch/confirm, `POST .../generate`, Drive export.
Composition namespace for persistence: `software-delivery:test-design`.
Chat routing clarifies incomplete Test Design commands (#304) and builds the
Start handoff only after a ready `tool_workflow` decision (intent + one Issue).

Enable with `DOMAIN_TOOL_PACKS=software-delivery`.

## Context selection policies (#674)

`build_context_selection_policies` registers purpose → evidence-role policies
as data for `AssembleProjectContext`. Exclusion is an empty role set (no
`excluded` token). The built-in core purpose `answer` is not registered here.

| Purpose | Evidence roles (by context) | Notes |
| --- | --- | --- |
| `test_design` | `business`/`api_contract` → behaviour; `frontend`/`backend` → behaviour+implementation; `documentation` → behaviour+conventions; `testing` → coverage+conventions; `operations` excluded | `claim_roles`: behaviour |
| `implementation_context` | behaviour from business/api_contract/documentation; implementation+conventions from frontend/backend/operations; coverage+conventions from testing | Declares two-hop `business —references→ api_operation ←references— frontend\|backend`; `derived_sections`: `technology_profile` |
| `requirement_status` | behaviour from business/api_contract/documentation; implementation from frontend/backend/operations; coverage from testing | `claim_roles`: behaviour |

Assertion rules (all three): `implements` (provider_declared / human_confirmed /
confirmed-inferred) → `implementation_evidence`; `references` → `mention`.
`test_generation` is intentionally unregistered until a dedicated ticket owns it.

## Project technology profile (#387 / #429)

[`project_profile/`](project_profile/) profiles client-supplied project evidence
into languages, frameworks, test frameworks, delivery, conventions, and
reusable components. Access is **role-neutral**: any allowlisted MCP caller
may use the same tool; there is no role parameter.

| Tool id | Arguments | Notes |
| --- | --- | --- |
| `software_delivery.project_profile` | `evidence` (groups of `{component?, files:[{path,content}]}`), optional `facets[]` | Read-only. `project_id` is rejected in Phase A. |

Supported automation / stack detectors (#387 + #429): Python manifests
(`pyproject.toml` / `requirements.txt`), Node (`package.json` → TypeScript /
Next.js / React), Playwright (deps + config depth), Pytest (runner; distinct
from `pytest_bdd`), Cypress, Selenium (direct bindings only), JUnit, TestNG,
Appium, Cucumber (framework/glue — not step extraction), Robot Framework,
Gherkin as `specification_syntaxes` (never reported as Cucumber), and delivery
(GitHub Actions job names + Dockerfile env **names**).

Reusable extraction is one plugin per framework under
[`project_profile/extractors/`](project_profile/extractors/) (Robot keywords,
Next/React paths, Playwright/Cypress/Selenium/Pytest content-backed kinds).
Cucumber `step_definition` components come only from a `#298`
`ReusableComponentSource` adapter
([`project_profile/adapters/`](project_profile/adapters/)); profiling does not
re-parse step definitions. Add a new framework by adding a detector/extractor
and registering it — no shared framework switch and no MCP schema change.

**Detection limitations:** versions only when exactly pinned (ranges,
`${properties}`, inherited BOM, and transitive-only deps omit version / do not
invent direct usage); reusable kinds require static content evidence (path or
directory presence alone is insufficient); Appium never invents
platform/device facts; same-role runners without separable suite ownership
(e.g. JUnit+TestNG deps only) are `ambiguous`; compatible different roles
(e.g. Selenium+Pytest, Cucumber+JUnit, Playwright+Cucumber) stay `detected`.
Cucumber is a complementary `bdd_framework` on `test_frameworks`, analogous to
JUnit’s non-competing `runner`—not the same pattern as execution frameworks
such as Playwright or Cypress. No model calls, no project code execution, no
YAML libraries. Evidence is untrusted; secret-bearing and excluded files are
dropped with sanitized diagnostics.

Composition wiring: [`composition/mcp/project_profile.py`](../../composition/mcp/project_profile.py).
Grant `software_delivery.project_profile` on the profile allowlist (Admin UI
`/settings/mcp` or `PUT /api/v1/admin/mcp/profiles/{id}/allowlist`).

## Work item configuration discovery (#410)

`software_delivery.discover_work_item_configuration` is one read-only MCP tool
(no approval) that describes what the workspace's connected tracker accepts.
Required `context` selects the question; each context accepts only its own
inputs (anything else is a `validation_error`, including any `workspace_id`,
which is always the authenticated caller's).

| `context` | Inputs | Answer |
| --- | --- | --- |
| `project` | `project` | work item types, components, link types |
| `create` | `project`, `work_item_type` (`provider_key` or name), optional `search` | required/optional fields, defaults, allowed values, custom fields, project-scoped assignable users |
| `edit` | `work_item`, optional `search` | editable fields and assignable users; the owning project is resolved and authorized first |
| `transition` | `work_item` | available transitions with their target state and transition-specific fields |

Results use neutral wrappers (`provider_key`, `display_name`, `kind`,
`supported_operations`, opaque `provider_metadata`) in `{supported, truncated,
items}` sections: a supported empty list, an unsupported capability and a
failure are three different outcomes. Provider text is untrusted
(`untrusted_provider_text: true`). Failures use distinct codes:
`unsupported_capability`, `missing_configuration`, `permission_denied`,
`rate_limited`, `connection_failed`, `temporarily_unavailable` (plus
`not_found`).

Jira Cloud and Data Center are served through the Hub edition routing; the
Jira project must be in the workspace's saved project selection. Pagination
fails closed: empty non-terminal pages, repeated or missing Cloud
`nextPageToken`s and exhausted page budgets raise `temporarily_unavailable`
instead of returning partial data. Assignable-user search is bounded and
reports `truncated: true` when it stops at its budget.

Investigation limits: the external `@atlassian-dc-mcp/jira` server returned
HTTP 429 against Data Center and no Cloud MCP server was tried, so Kernector
does not depend on either at runtime. Behavior is verified only by offline
contract tests (`test/composition/work_item_config_contract/`); it has not been
verified against live Jira Cloud or Data Center. Xray-specific discovery stays
with #402; this tool never mutates.

Composition wiring: [`composition/mcp/work_item_config.py`](../../composition/mcp/work_item_config.py)
and [`composition/jira/work_item_config.py`](../../composition/jira/work_item_config.py).
Grant `software_delivery.discover_work_item_configuration` on the profile
allowlist.

## Work item creation contract (#648)

Feature #610 defines a provider-agnostic create contract in
`application/work_items/` (models, pure validator, ports, native +
client-supplied metadata). This Story does **not** add a pack create tool;
execution (#653), approval (#651), AI (#650), and client-mediated MCP (#655)
come later.

| Piece | Role |
| --- | --- |
| `CreateWorkItemPayload` / `FieldValue` / `CreateOutcome` | Frozen create shapes; verified success only via `created` + `is_verified_success` |
| `CreateMetadata` | Provenance `native_discovery` \| `client_supplied`; types, fields, users, components, link types |
| `validate_create_payload` | Pure; collects all issues; binds payload to metadata; rejects managed writes on client metadata |
| `NativeCreateMetadataSource` | Thin wrapper over #410 discovery; failures surface as the same seven categories |
| `parse_client_supplied_create_metadata` | Versioned `v1` with strict bounds and secret-key rejection |
| `to_tool_failure` | Single #410 + create → domain tool taxonomy map |

Execution modes: `kernector_managed` (Kernector writes) and `client_mediated`
(external client reports). Client-mediated capability verification, handoff,
and trust rules are in [ADR 0018](../../docs/adr/0018-client-mediated-work-item-execution.md)
and `docs/spikes/649-external-mcp-execution/` (#649 research; #655 implements
tools).

## Test Design over MCP (#338)

[`tools/test_design_mcp.py`](tools/test_design_mcp.py) exposes the same
workflow to allowlisted MCP clients. The pack owns the tool ids and dispatch;
composition ([`composition/mcp/test_design.py`](../../composition/mcp/test_design.py))
owns the argument/result schemas and projection. `build_mcp_tools()`
contributes these tools only when composition supplies a workspace-bound
`test_design_binding`. The pack never sees the workspace id.

| Tool id | Arguments | Existing operation |
| --- | --- | --- |
| `software_delivery.test_design_start` | `provider` (one of the providers registered in the deployment: `github`, and `jira` when Jira Data Center is configured) and `locator` (for `github`, an Issue URL or `owner/repo#number`; for `jira`, a key `PROJ-123` or browse URL). Deprecated for one release: `issue_locator` alone, GitHub only (same as `provider: github`) | create draft from the chosen provider's source (#356) |
| `software_delivery.test_design_start_from_text` | `ticket_identifier` (single token, e.g. `PROJ-123`), `title`, `body`, optional `acceptance_criteria`, optional `source_url` (http/https) | create a `client_supplied` draft from content the client already fetched (#355) |
| `software_delivery.test_design_get` | `draft_id` | read draft |
| `software_delivery.test_design_confirm` | `draft_id`, `expected_version`, `candidate_ids` (1 to 40) | patch selection, then confirm |
| `software_delivery.test_design_generate` | `draft_id`, `expected_version`, optional `candidate_ids` (at most 20), optional `test_type` (`manual` or `cucumber`, applied to every generated case), `type_overrides[{candidate_id, test_type}]` (per-candidate exceptions), `overwrite_edited` | #300 generate |
| `software_delivery.test_design_export` | `draft_id`, required `format` (`gherkin` or `markdown`) | render the selected, available cases as one file: `gherkin` returns a `.feature` file of BDD cases, `markdown` returns an `.md` file of manual cases (`format`, `filename`, `suggested_path`, `content`, `case_count`); no model call |
| `software_delivery.test_design_confirm_profile` | `draft_id`, `expected_version`, `framework_id`, `profile_fingerprint`, `evidence[]` (same client-supplied project-profile evidence as `software_delivery.project_profile`), optional `component_id` | #368 confirm framework selection; composition recomputes the profile and rejects a forged fingerprint; ambiguous frameworks require an explicit user choice |
| `software_delivery.test_design_generate_fw` | `draft_id`, `expected_version` | #368 generate framework files from the confirmed selection; MVP supports `robot_framework` only; other confirmed frameworks return `unsupported_framework`; missing keywords are `implementation_required` (no stubs) |

- MCP clients see each tool id with dots replaced by underscores (for example
  `software_delivery_test_design_start`), because clients such as Cursor
  rewrite dotted names. Profile allowlists still use the dotted ids, and
  calls accept either form.
- The export tool needs `format` passed explicitly: `markdown` for manual
  tests, `gherkin` for BDD scenarios. `test_type=cucumber` means a Gherkin BDD
  scenario, not a Cucumber runtime. Framework-aware generation (#368) is a
  separate stage: call `project_profile` with project evidence, then
  `test_design_confirm_profile` with the same evidence and fingerprint, then
  `test_design_generate_fw`. Only `robot_framework` is supported
  in the MVP; other frameworks return `unsupported_framework`. Robot Framework
  is a **dev/test-only** dependency for syntax checks of generated suites, not
  a runtime dependency. Kernector does not write files; the
  client saves `content` inside the user's project workspace (never a temp or
  scratchpad directory), following the repository's existing test folder and
  naming. `suggested_path` is only a fallback hint, and the client asks the
  user for a path when the destination cannot be inferred.
- The tool descriptions tell the client agent to show the suggested titles and
  let the user choose which to keep, then ask whether one test type applies
  to all of them or the type is chosen per test, before generating. The
  server does not enforce this pause.
- Export returns the file text only; Kernector never writes into the
  client's workspace. The client agent saves `content` where the user
  chooses, so it needs a mode that allows edits.
- `candidate_id` values (`cand-1`, `cand-2`, …) are assigned by the server in
  suggestion order and are keys local to the draft, used only by confirm and
  generate. They are not test-management ids; a later export or sync creates
  those.
- Manual cases carry `steps` and `expected_result`. Cucumber cases leave those
  empty and put their Given/When/Then lines in `gherkin`, with the shared
  `Feature` and `Background` under `cucumber`.
- A generated Cucumber case whose `Examples` table disagrees with its steps
  (no `<placeholder>` used, a column no step reads, or a placeholder with no
  column) is regenerated once with the specific problem. If the retry still
  uses no placeholder, the `Examples` table is dropped so the scenario claims
  only what its literal steps test.

- The `provider` enum in the start tool's schema, and the provider list in its
  description, are built from the registered Test Design sources, so a
  deployment advertises only the trackers it can read. Pass either `provider`
  with `locator`, or `issue_locator` alone; any other combination, or a
  provider that is not registered, returns `validation_error` before any
  workflow call.
- `issue_locator` is deprecated and will be removed after one release. It is
  a GitHub-only alias for `provider: github`: a Jira key or browse URL passed
  as `issue_locator` returns `validation_error` telling the client to retry
  with the provider that accepts it (`unsupported_source` when no registered
  provider does).
- Arguments are strict (`additionalProperties: false`); `workspace_id` and
  `conversation_id` are never accepted. Each MCP draft gets a server-generated
  `mcp-<uuid>` conversation id, so it cannot collide with a chat conversation.
- Results omit `workspace_id`, `conversation_id`, `evidence_fingerprint`, the
  draft-level `source_reference`, and any OAuth or provider data. Candidate
  `evidence_references` still carry the Issue `source_id`
  (`issue:<GitHub node id>`).
- `untrusted_model_output` marks model-generated text only: suggested
  candidates, generated cases, and the shared Cucumber feature and background.
  User-added (`origin: manual`) candidates are `false`. Server metadata
  (`draft_id`, `status`, `version`, ids) carries no marker.
- Confirm makes two compare-and-swap writes, so the version advances by 2 from
  `coverage_review` (by 1 when already `ready` with the same selection). If
  confirm fails after the selection is saved (for example
  `evidence_changed`), re-read with `software_delivery.test_design_get`.
- Errors: `validation_error`, `not_found` (unknown and other-workspace drafts
  are identical), `version_conflict`, `evidence_changed`,
  `source_not_connected`, `insufficient_evidence`, `unsupported_source` (no
  registered provider accepts the `locator`), otherwise `internal_error`. When
  the chosen provider rejects a `locator` another registered provider accepts,
  the result is `validation_error` with the fixed message "Another connected
  provider accepts this locator; retry with that provider" and no hint.
  `not_found` and `source_not_connected` payloads are identical whichever
  provider was chosen. Nothing is published externally.
- `source_not_connected` payloads also carry
  `"legacy_code": "github_not_connected"` for one release so existing clients
  keep working. Match on `code`; `legacy_code` will be removed.
- Live sources are resolved through the composition-owned Test Design source
  registry (#351). GitHub Issues is always registered and Jira Data Center
  when configured (#353); drafts persist their `source_provider` so confirm
  and generate re-fetch from the same one.

### Live vs client-supplied evidence (#355)

Use `test_design_start` when Kernector is connected to the tracker: it fetches
the Issue live, and confirm and generate re-fetch it, returning
`evidence_changed` if the Issue moved. Use `test_design_start_from_text`
when the client already has the Issue through its own tools (Jira, GitHub or
GitLab MCP servers, `gh`, GraphQL) and Kernector has no connection to that
tracker.

- Every draft result, and the `export` result, carries
  `evidence_origin`: `live` or `client_supplied`. `client_supplied` means
  Kernector did not verify the content against a live source.
- Client-supplied content is rendered once into one canonical evidence text
  ([`test_design/client_evidence.py`](test_design/client_evidence.py)),
  budgeted, and stored with the draft. Confirm and generate reuse it and never
  call a source reader, so the fingerprint cannot change. To change the
  evidence, start a new draft.
- The stored evidence is internal: no MCP result echoes the supplied body,
  acceptance criteria or source URL. Only `evidence_origin` is exposed.
- Supplied content is untrusted input. It goes inside the same defanged
  evidence delimiters as live evidence; `ticket_identifier` must be a single
  token (no whitespace, not a bare number) because it reaches the prompt
  outside those delimiters. Oversized or invalid payloads (title, body,
  acceptance criteria and source URL together over 9,775 characters, URL over
  2,048, unknown fields) return `validation_error` before any workflow call.
  The 9,775 limit is the 10,000-character evidence budget minus the worst-case
  rendering overhead (headings, blank lines and a 160-character ticket line). The combined limit is stated in the tool and
  `body` descriptions, and exceeding it returns a specific message telling the
  client to shorten the body and keep the acceptance criteria. Supplied content
  is never truncated, so acceptance criteria always reach the model in full.
- The tool needs its own profile-allowlist entry; granting
  `test_design_start` does not enable it.

#### Choosing the start tool (#361)

| Scenario | Client tracker tools      | Kernector                                       | Use               |
| -------- | ------------------------- | ----------------------------------------------- | ----------------- |
| 1        | same tracker              | same tracker                                    | `start`           |
| 2        | can read the issue        | not connected, other instance, or no permission | `start_from_text` |
| 3        | none                      | connected                                       | `start`           |
| 4        | wrong project or instance | correct                                         | `start`           |

- Try `test_design_start` first, with the issue's `provider` and the full
  Issue or browse URL as `locator` when you have one. A bare key is read from
  the tracker Kernector is connected to, which may be a different instance
  with the same key. A tracker Kernector has no source for is not in the
  `provider` enum (`validation_error`); a locator another registered provider
  accepts returns `validation_error` asking to retry with that provider; a
  locator no registered provider accepts (for example a browse URL from
  another instance) returns `unsupported_source`.

  ```json
  {"provider": "jira", "locator": "https://jira.example.com/browse/PROJ-123"}
  {"provider": "github", "locator": "https://github.com/acme/app/issues/7"}
  ```
- When `test_design_start` fails with `source_not_connected`, `not_found` or
  `unsupported_source`, the payload carries a fixed `hint` pointing to
  `test_design_start_from_text`, but only when that tool is contributed and
  effective for the caller (allowlisted, pack enabled). Otherwise the payload
  is unchanged, so it reveals nothing about tools the caller cannot use. The
  hint carries no instance URL or provider detail.
- Scenario 4 cannot be detected: when the client fetches the wrong issue with
  its own tools and calls `test_design_start_from_text`, Kernector accepts the
  content unverified. `evidence_origin: client_supplied` is the only signal.
- Decided: a `source_url` on the instance Kernector is connected to gets no
  warning or redirect, because "same instance, Kernector has no permission"
  is a valid `start_from_text` case.
- Decided: no capabilities tool listing the trackers and instances Kernector
  can read. It would reveal connected sources, and the failure hint already
  covers recovery.
