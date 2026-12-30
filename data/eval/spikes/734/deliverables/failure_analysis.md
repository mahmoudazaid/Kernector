# Failure analysis

No measured Config A–G/F case failures exist because **no eligible frozen cases were executed**.

## Planned RCA taxonomy (for future runs)

Retrieval · Chunking · Ranking · Relationship discovery · Context assembly · Temporal reasoning · Missing evidence · LLM reasoning · Citation generation · Graph traversal · API change classification

## Process

1. Score against frozen GT holdout only
2. Classify each FN/FP into taxonomy above
3. Ablate fixes on a **separate development** split
4. Never tune on the final holdout

Status: **awaiting first measured run**.
