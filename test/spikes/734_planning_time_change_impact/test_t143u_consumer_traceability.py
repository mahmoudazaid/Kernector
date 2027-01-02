"""Evaluation-only consumer traceability regressions for #733 t143u."""

from __future__ import annotations

from poc.consumer_traceability import classify_downstream, private_api_needles


def test_missing_consumers_are_not_applicable() -> None:
    classified = classify_downstream(consumers=[], jira_refs=[], tests=[])
    assert classified["downstream_impact"] == "NOT_APPLICABLE"
    assert classified["consumers"] == []


def test_consumers_without_jira_or_tests_are_blocked() -> None:
    classified = classify_downstream(
        consumers=[{"file": "shopnova/api.py", "line": 1}],
        jira_refs=[],
        tests=[],
    )
    assert classified["downstream_impact"] == "BLOCKED_MISSING_EVIDENCE"


def test_bundled_hash_substrings_are_not_consumer_hits(tmp_path) -> None:
    from poc.consumer_traceability import search_consumer_evidence

    bundle = tmp_path / "frappe" / "public" / "dist" / "js"
    bundle.mkdir(parents=True)
    (bundle / "onboarding_tours.bundle.LXG2AWXU.js").write_text(
        'sourceMappingURL=onboarding_tours.bundle.LXG2AWXU.js.map\n',
        encoding="utf-8",
    )
    hits = search_consumer_evidence(
        needles=["AWX"],
        roots={"frappe": tmp_path / "frappe"},
    )
    assert hits == []


def test_private_needles_do_not_encode_scenario_answers() -> None:
    needles_a = private_api_needles("private_spec_a")
    needles_b = private_api_needles("private_spec_b")
    assert needles_a
    assert needles_b
    assert "breaking" not in " ".join(needles_a + needles_b)
    assert "NOT_APPLICABLE" not in " ".join(needles_a + needles_b)
