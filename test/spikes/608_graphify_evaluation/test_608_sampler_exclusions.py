"""PROTOCOL §3 sampler exclusions use body text + manual PR review list."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "data" / "eval" / "spikes" / "608" / "scripts" / "sample_public_prs.py"


def _load():
    spec = importlib.util.spec_from_file_location("sample_public_prs_608", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_codegen_in_body_excludes_api_updates_titles() -> None:
    mod = _load()
    reason = mod.exclusion_reason_for_pr(
        {
            "number": 999001,
            "title": "API Updates for beta branch",
            "body": (
                "Codegen for openapi v217. cc @stripe/api-libraries\n\n"
                "## Changelog\n\n* Add Quote.mark_stale_quote\n"
            ),
        },
        files=["stripe/api_resources/quote.py"],
        consumer_repo="stripe/stripe-python",
    )
    assert reason == "regen_only_codegen"


def test_manual_exclusions_for_logger_and_request_logs() -> None:
    mod = _load()
    assert (
        mod.exclusion_reason_for_pr(
            {"number": 913, "title": "Pass params into logger.{info,debug}", "body": "x" * 40},
            files=["stripe/stripe.py"],
            consumer_repo="stripe/stripe-python",
        )
        == "unrelated_to_producer_api_change"
    )
    assert (
        mod.exclusion_reason_for_pr(
            {
                "number": 178,
                "title": "Change request logs to debug level",
                "body": "Make request logs quieter.",
            },
            files=["openai/api_requestor.py"],
            consumer_repo="openai/openai-python",
        )
        == "unrelated_to_producer_api_change"
    )


def test_manual_list_covers_round1_codegen_prs() -> None:
    mod = _load()
    for number in (912, 914, 915, 917, 920, 921, 924, 931):
        assert (
            mod.exclusion_reason_for_pr(
                {"number": number, "title": "API Updates", "body": "noop"},
                files=["stripe/x.py"],
                consumer_repo="stripe/stripe-python",
            )
            == "regen_only_codegen"
        )


def test_round3_manual_and_merge_heuristics() -> None:
    mod = _load()
    assert (
        mod.exclusion_reason_for_pr(
            {"number": 943, "title": "Merge master into beta", "body": "sync"},
            files=["stripe/x.py"],
            consumer_repo="stripe/stripe-python",
        )
        == "unrelated_to_producer_api_change"
    )
    assert (
        mod.exclusion_reason_for_pr(
            {"number": 1008, "title": "Remove six", "body": "cleanup"},
            files=["stripe/x.py"],
            consumer_repo="stripe/stripe-python",
        )
        == "unrelated_to_producer_api_change"
    )
    assert (
        mod.exclusion_reason_for_pr(
            {
                "number": 999999,
                "title": "Merge master into beta branch",
                "body": "routine sync",
            },
            files=["stripe/x.py"],
            consumer_repo="stripe/stripe-python",
        )
        == "unrelated_to_producer_api_change"
    )


def test_sampler_always_writes_draft_status(tmp_path, monkeypatch) -> None:
    """Sampling never auto-freezes; humans freeze after PROTOCOL §3 review."""
    mod = _load()
    monkeypatch.setattr(mod, "OUT", tmp_path)
    monkeypatch.setattr(
        mod,
        "sample_pair",
        lambda pair: (
            [
                {
                    "case_id": f"{pair['pair_id']}-{i:02d}",
                    "pair_id": pair["pair_id"],
                    "producer_repo": pair["producer_repo"],
                    "consumer_repo": pair["consumer_repo"],
                    "pr_number": i,
                    "pr_url": f"https://example.test/{i}",
                    "eligibility": "eligible",
                    "planning_input_reconstructable": True,
                }
                for i in range(1, 11)
            ],
            [],
        ),
    )
    assert mod.main() == 0
    written = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert written["status"] == "draft"
    assert len(written["cases"]) == 20
