#!/usr/bin/env bash
# Non-mutating Web quality gates shared by CI and publish workflows.
set -euo pipefail

cd "$(dirname "$0")/../../web"
npm run format:check
npm run lint:ci
npm run typecheck
