# Operation-specific capability requirements (#649)

| Operation | Minimum for usable guidance | Side-effect | Evidence for execution guidance |
| --- | --- | --- | --- |
| discover_metadata | Schema or runtime showing project/type/field discovery (may be partial via sub-ops) | Read | Schema-supported for draft UI; handoff needs field-level rules |
| discover_assignable_users | Tool + project-scoped args | Read | Same |
| discover_issue_types | Types / create-meta tool | Read | Same |
| discover_create_fields | Required/optional/defaults/allowed | Read | Same |
| discover_priorities / severities / components / custom_field_allowed_values / link_types / transitions | Per-field matrix | Read | Same |
| create_work_item | Create tool mapped; result shape for ids | Write | Explicit mapping; **production handoff requires `runtime_verified`**; first-use `capability_probe` may run from schema_supported + HITL + isolated project; schema_supported may draft only |
| update_work_item | Update tool + id binding | Write | Same (future; not #655 create) |
| search_work_items | Search/JQL/WIQL tool | Read | Schema or runtime; reconciliation research (RQ-4) |
| report_create_result | Kernector report contract | Kernector (#655) | Handoff/outcome docs |
| future_* | Add requirements row + harness tests; tools without the op stay unsupported/unmapped | — | No full spike required |

Tools need **not** support every operation.
