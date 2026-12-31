# Project Intelligence fixture v1 — Part A0 + assembly gold (#673)

Profile-evidence subset for [#387](https://github.com/mahmoudazaid/Kernector/issues/387) Phase A,
[#429](https://github.com/mahmoudazaid/Kernector/issues/429) automation framework extension,
and [#371](https://github.com/mahmoudazaid/Kernector/issues/371) Part A0.

**In scope here:** technology-profile files, profile variants,
`gold/profile_proj.yaml` with client-declared component labels, and the
[#673](https://github.com/mahmoudazaid/Kernector/issues/673) assembly fixtures:

- `jira/PROJ-123.json`, `PROJ-130.json`, `PROJ-140.json`, `PAY-123.json`
- `acme/proj-orders/orders/cancel.py`, `acme/proj-orders/docs/orders.md`
- existing `acme/proj-tests/tests/orders/cancel_order.robot`
- `gold/context_PROJ-123.yaml` (AC1 expected anchors / verified related; PAY
  excluded)
- `gold/conflicts.yaml` (#675 structural kinds + evidence)
- `api/broken.yaml` (#675 malformed contract → `unsupported`)
- `gold/components.yaml` (#676 artifact → component labels, including the
  `pay-web` decoy)
- `acme/pay-web/CancelButton.tsx` (#676 PAY decoy; never in a `proj` bundle)
- `acme/proj-orders/api/openapi.yaml` (#676 AC14 `cancelOrder` object)

**Out of scope:** full relationships gold evaluation runner and the rest of
`#371` Part A automation beyond these assembly seeds.

A0 multi-component sample still centers on **Robot Framework** (`proj-tests`) and
**Playwright** (`proj-e2e`). Additional #429 detector coverage uses offline
inline fixtures in
`test/packs/software_delivery/project_profile/test_automation_frameworks.py`
and `test_framework_matrix.py` (Cypress, Selenium, Pytest, JUnit, TestNG,
Appium, Cucumber, multi-role coexistence / conflict).
