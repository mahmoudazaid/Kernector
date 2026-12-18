"""Seam 4: running workloads with fakes must not load LangChain modules."""

from __future__ import annotations

import sys

from infrastructure.eval.langfuse import InMemoryEvaluationRecorder
from spikes.langfuse_poc.runner import run_all

FORBIDDEN = ("langchain", "langgraph", "langsmith")


def test_run_all_does_not_import_langchain_stack() -> None:
    before = {name for name in sys.modules if name.split(".")[0] in FORBIDDEN}
    # Clear any prior contamination from other tests in this process.
    for name in list(sys.modules):
        root = name.split(".")[0]
        if root in FORBIDDEN:
            del sys.modules[name]

    recorder = InMemoryEvaluationRecorder()
    run_all(recorder)

    loaded = sorted(
        name
        for name in sys.modules
        if name.split(".")[0] in FORBIDDEN
    )
    assert loaded == [], f"forbidden modules loaded: {loaded}; prior={before}"
