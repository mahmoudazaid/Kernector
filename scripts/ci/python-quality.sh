#!/usr/bin/env bash
# Non-mutating Python quality gates shared by CI and publish workflows.
set -euo pipefail

uv run ruff check --output-format=github .
uv run ruff format --check .
uv run pyright
