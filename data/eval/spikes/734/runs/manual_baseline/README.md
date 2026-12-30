# Manual baseline captures (PROTOCOL §11)

Measure on a comparable subset (synthetic fixtures in CI until ShopNova evaluation authorization):

- Manual impact-analysis time
- Kernector-assisted time
- Config G–assisted time (when the external toolchain is runnable)
- Verification / correction effort
- Missed-impact and false-positive investigation effort
- Net savings and cost per completed analysis (pair via `summarize_pair`; condition retained in the summary)

Control for reviewer experience / learning order (`order_index`, `reviewer_experience_band`).

Validate/append with:

```bash
uv run python data/eval/spikes/734/scripts/capture_manual_baseline.py \
  --input path/to/capture.json
```

Do not shrink PROTOCOL §11 scope. ShopNova-backed captures require evaluation authorization.
