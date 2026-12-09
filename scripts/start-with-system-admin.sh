#!/usr/bin/env bash
# Start Compose and grant System Admin to an existing local user.
#
# Usage (from repo root):
#   ./scripts/start-with-system-admin.sh
#
# Optional env:
#   ADMIN_USERNAME   default: admin  (must already exist)
#   KERNECTOR_IMAGE_TAG / compose ports — same as compose.yaml
#
# Always runs inside the API container against the Compose auth DB
# (/data/auth/auth.sqlite). Idempotent when the user is already admin.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

ADMIN_USERNAME="${ADMIN_USERNAME:-admin}"
API_PORT="${KERNECTOR_API_PORT:-8000}"
WEB_PORT="${KERNECTOR_WEB_PORT:-3000}"

if [[ ! -f .env ]]; then
  if [[ -f .env.example ]]; then
    cp .env.example .env
    echo "==> Created .env from .env.example"
  else
    echo "missing .env (and no .env.example to copy)" >&2
    exit 1
  fi
fi

echo "==> Starting Compose"
docker compose up -d --pull missing

wait_http() {
  local url=$1
  for _ in $(seq 1 60); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "timeout waiting for $url" >&2
  docker compose ps >&2
  docker compose logs --tail=80 api >&2
  return 1
}

echo "==> Waiting for API health"
wait_http "http://127.0.0.1:${API_PORT}/health"

echo "==> Ensuring System Admin '${ADMIN_USERNAME}'"
docker compose exec -T \
  -e ADMIN_USERNAME="$ADMIN_USERNAME" \
  api python - <<'PY'
from __future__ import annotations

import os
import sys

from application.errors import ConfigurationError
from composition.auth import build_auth_store, grant_workspace_access
from composition.auth.system_admin import bootstrap_or_grant_system_admin

username = os.environ["ADMIN_USERNAME"]
store = build_auth_store()

user = store.get_user_by_username(username)
if user is None:
    print(
        f"user {username!r} not found; create it first "
        "(presentation.cli.create_user)",
        file=sys.stderr,
    )
    raise SystemExit(2)

role = store.get_system_role(user.user_id)
already_admin = (
    role is not None
    and role.role == "system_admin"
    and role.status == "active"
)
if already_admin:
    print(f"system_admin already active for {username!r} ({user.user_id})")
else:
    enabled = store.count_enabled_system_admins()
    actor = None
    if enabled > 0:
        for candidate in store.list_users():
            cand_role = store.get_system_role(candidate.user_id)
            if (
                cand_role is not None
                and cand_role.role == "system_admin"
                and cand_role.status == "active"
                and candidate.status == "active"
            ):
                actor = candidate.username
                break
        if actor is None:
            print(
                "enabled System Admin count > 0 but none found to act as --actor",
                file=sys.stderr,
            )
            raise SystemExit(2)
    try:
        granted = bootstrap_or_grant_system_admin(
            username, actor_username=actor
        )
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2) from error
    print(
        f"system_admin granted user_id={granted.user_id} username={username}"
    )

try:
    access = grant_workspace_access(
        username=username,
        all_existing_projects=True,
        role="workspace_admin",
    )
except ConfigurationError as error:
    print(str(error), file=sys.stderr)
    raise SystemExit(2) from error

projects = ", ".join(access.project_ids) if access.project_ids else "(none yet)"
print(
    f"workspace {access.workspace_id} role={access.role} projects={projects}"
)
PY

echo
echo "Hub:  http://localhost:${WEB_PORT}"
echo "User: ${ADMIN_USERNAME} (must already exist)"
