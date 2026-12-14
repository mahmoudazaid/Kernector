"""Architecture boundary: production composition must not import #734 eval."""

from __future__ import annotations

from pathlib import Path

FORBIDDEN_SNIPPETS = (
    "data.eval.spikes.734",
    "data/eval/spikes/734",
    "contracts.dataset",
    "spike734",
)


def test_production_trees_do_not_reference_734_eval_harness() -> None:
    roots = [
        Path("application"),
        Path("composition"),
        Path("presentation"),
        Path("domain"),
        Path("packs"),
    ]
    offenders: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            for snippet in FORBIDDEN_SNIPPETS:
                if snippet in text:
                    offenders.append(f"{path}: {snippet}")
    assert offenders == []
