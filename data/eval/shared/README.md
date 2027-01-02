# Shared evaluation utilities

Provider-agnostic loaders, schemas, scoring, validation, and reporting reused
from the #734 contracts. Spike-specific modules stay under `spikes/734/contracts/`:

- `source_identity.py`
- `competitor_matrix.py`
- `manual_baseline.py`

## Import

Add `data/eval` to `sys.path`, then import canonical modules:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("data/eval").resolve()))

from shared.loaders.dataset import load_shopnova_v1, require_approved_corpus
from shared.schemas.ground_truth import validate_ground_truth
from shared.scoring.offline_scorer import score_cases
```

Existing #734 consumers may keep `from contracts...` imports. Those modules
are compatibility shims that re-export `shared.*`.

Immutable source snapshots live in `shared/snapshots/`. Capture writes a
sanitized manifest and a gitignored private archive. Graphify indexes bind to
snapshot IDs and content hashes. Historical indexes stay unverified unless
independently matched.

Production packages must not import `shared` or `contracts`.
