# ERPNext source snapshot v1

ERPNext working tree was dirty at capture because `islands/yarn.lock` differed
from pin `316a03a7b660b672b40f23c75c920128a924669e`. Included application files
matched that pin. The dirty tree is still captured as a snapshot rather than
relying on HEAD alone.

Committed: `manifest.json`.

Private archive (gitignored):

```text
data/eval/datasets/private/erpnext/source_snapshots/v1/source.zip
```

Do not overwrite this snapshot. Content changes require `v2`.
