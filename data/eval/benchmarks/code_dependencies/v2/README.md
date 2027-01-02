# Code-dependencies prospective benchmark v2

Thirty proposed change scenarios bound to the verified ShopNova,
ERPNext, and Frappe snapshots. Requirements and draft labels were
prepared independently of Graphify and Kernector predictions.

These cases are prospective, not historical. They do not reconstruct
planning-time snapshots and they do not replace the historical 30
code-dependency cases in `benchmarks/code_dependencies/`.

ShopNova snapshot has no unit tests. Native ERPNext and Frappe tests
are cited only where a scenario touches that native behavior.
Eligible freeze count is 0. Labels stay draft pending owner review.

This directory is not a completed benchmark.

t170u corrected draft labels after owner findings. Keep and preserve
requirements are supporting evidence when current behavior already holds.
PROS-017 records a test-assertion change rather than a required
production-code impact. Existing schema and CSS registration stay
supporting evidence. Prediction queries omit unique field and SKU tokens.
Labels remain draft. Eligible freeze count is 0.
