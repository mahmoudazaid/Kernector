# t170u exploratory comparison

Diagnostic only. Not acceptance-grade. Labels remain draft and unfrozen.
Historical #733 results and the canonical dashboard were not overwritten.
Held-out cases were scored after retrieval and were not used for tuning.

Code systems used identical `cases.json` queries and snapshot/pin trees:
- Kernector RAG: lexical file retrieval baseline
- Native Graphify: G1 CLI retrieval
- Integrated Graphify: G7

Retrieval, dependency, and contract-classification metrics are separate
from end-to-end impact. File retrieval was not scored as impact.
Dependency edges were not predicted, so dependency accuracy is unscored.
Keep/preserve cases with empty required impact gold stay unscored.
API downstream impact remains UNKNOWN and unscored.

Config A ask/impact classification and Config G MCP session were blocked
rather than simulated. See `code_retrieval.json` blockers.
