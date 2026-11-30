#!/usr/bin/env bash
# Fresh-install + upgrade smoke for Compose (#486/#448).
#
# TAG_A may be previous :stable (older entrypoint). Current compose.yaml always
# targets presentation.cli.migrate, so the baseline install overrides migrate
# when TAG_A lacks that module. TAG_B (candidate) always uses compose.yaml as-is.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PROJECT="kernector-smoke-$$"
TAG_A="${SMOKE_TAG_A:-smoke-a}"
TAG_B="${SMOKE_TAG_B:-smoke-b}"
ENV_FILE="${ROOT}/.tmp-compose-smoke.env"
MIGRATE_OVERRIDE="${ROOT}/.tmp-compose-smoke.migrate.yaml"
API_IMAGE="ghcr.io/mahmoudazaid/kernector-api"

cleanup() {
  docker compose -p "$PROJECT" down -v --remove-orphans >/dev/null 2>&1 || true
  rm -f "$ENV_FILE" "$MIGRATE_OVERRIDE"
}
trap cleanup EXIT

cat >"$ENV_FILE" <<EOF
ADMIN_API_TOKEN=smoke-admin-token
AUTH_CSRF_KEY=smoke-csrf-key-change-me-32chars
DOCUMENT_CATALOG_WORKSPACE_ID=local
HTTP_DEV_CORS=true
HTTP_CORS_ORIGINS=http://localhost:3000
MCP_ALLOWED_HOSTS=127.0.0.1:8100,localhost:8100
AUTH_TRUSTED_ORIGINS=http://localhost:3000
EOF

resolve_migrate_module() {
  local tag=$1
  if docker run --rm --entrypoint python "${API_IMAGE}:${tag}" -c \
    "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('presentation.cli.migrate') else 1)"; then
    echo "presentation.cli.migrate"
  else
    echo "presentation.cli.migrate_sqlite"
  fi
}

compose_baseline() {
  # Baseline may need a migrate command older images still ship.
  if [[ -f "$MIGRATE_OVERRIDE" ]]; then
    docker compose -p "$PROJECT" -f compose.yaml -f "$MIGRATE_OVERRIDE" \
      --env-file "$ENV_FILE" "$@"
  else
    docker compose -p "$PROJECT" --env-file "$ENV_FILE" "$@"
  fi
}

compose_candidate() {
  # Candidate always matches checked-out compose.yaml.
  docker compose -p "$PROJECT" --env-file "$ENV_FILE" "$@"
}

wait_http() {
  local url=$1
  for _ in $(seq 1 60); do
    if curl -fsS "$url" >/dev/null; then
      return 0
    fi
    sleep 2
  done
  echo "timeout waiting for $url" >&2
  docker compose -p "$PROJECT" ps
  docker compose -p "$PROJECT" logs
  return 1
}

seed_markers() {
  # Seed only uses APIs available in the running image.
  # Compose migrate already ran; do not import composition.sqlite_migrate here.
  docker compose -p "$PROJECT" exec -T api \
    python - <<'PY'
from pathlib import Path
import sqlite3
from composition import load_runtime_settings
from composition.auth import create_local_user

settings = load_runtime_settings()
create_local_user("smoke-user", "smoke-password-ok")
catalog = settings.document_catalog.sql_path
assert catalog is not None
conn = sqlite3.connect(catalog)
conn.execute("CREATE TABLE IF NOT EXISTS smoke_marker (id INTEGER PRIMARY KEY, note TEXT)")
conn.execute("INSERT OR REPLACE INTO smoke_marker (id, note) VALUES (1, 'persist-me')")
conn.commit()
conn.close()
chroma = Path(settings.chroma.persist_path)
chroma.mkdir(parents=True, exist_ok=True)
(chroma / "smoke.txt").write_text("vector-ish", encoding="utf-8")
print("seeded")
PY
}

confirm_persistence() {
  docker compose -p "$PROJECT" exec -T api \
    python - <<'PY'
import sqlite3
from pathlib import Path
from composition import load_runtime_settings
from infrastructure.auth.sql_store import SqlAuthStore

settings = load_runtime_settings()
store = SqlAuthStore(settings.auth.sql_path)
user = store.get_user_by_username("smoke-user")
assert user is not None, "user missing after upgrade"
catalog = settings.document_catalog.sql_path
conn = sqlite3.connect(catalog)
row = conn.execute("SELECT note FROM smoke_marker WHERE id = 1").fetchone()
conn.close()
assert row == ("persist-me",), row
assert (Path(settings.chroma.persist_path) / "smoke.txt").read_text(encoding="utf-8") == "vector-ish"
print("persistence ok")
PY
}

if [[ "${SMOKE_SKIP_BUILD:-0}" != "1" ]]; then
  echo "==> Building images ($TAG_A)"
  docker build -f deploy/docker/Dockerfile.api -t "${API_IMAGE}:${TAG_A}" .
  docker build -f deploy/docker/Dockerfile.web -t "ghcr.io/mahmoudazaid/kernector-web:${TAG_A}" .
else
  echo "==> Using pre-pulled images ($TAG_A)"
fi

MIGRATE_MODULE="$(resolve_migrate_module "$TAG_A")"
rm -f "$MIGRATE_OVERRIDE"
if [[ "$MIGRATE_MODULE" != "presentation.cli.migrate" ]]; then
  echo "==> Baseline migrate override: $MIGRATE_MODULE (image lacks presentation.cli.migrate)"
  cat >"$MIGRATE_OVERRIDE" <<EOF
services:
  migrate:
    command: ["python", "-m", "${MIGRATE_MODULE}"]
EOF
fi

echo "==> Fresh install ($TAG_A)"
export KERNECTOR_IMAGE_TAG="$TAG_A"
compose_baseline up -d --pull missing
API_PORT="$(compose_baseline port api 8000 | awk -F: '{print $NF}')"
WEB_PORT="$(compose_baseline port web 3000 | awk -F: '{print $NF}')"
MCP_PORT="$(compose_baseline port mcp 8100 | awk -F: '{print $NF}')"

wait_http "http://127.0.0.1:${API_PORT}/health"
wait_http "http://127.0.0.1:${WEB_PORT}/api/healthz"
wait_http "http://127.0.0.1:${MCP_PORT}/healthz"

echo "==> Seed local user + catalog marker"
seed_markers

echo "==> Idempotent migrate on restart"
compose_baseline up -d --force-recreate migrate
compose_baseline up -d

if [[ "${SMOKE_SKIP_BUILD:-0}" != "1" && "$TAG_B" != "$TAG_A" ]]; then
  echo "==> Build upgrade images ($TAG_B)"
  docker build -f deploy/docker/Dockerfile.api -t "${API_IMAGE}:${TAG_B}" .
  docker build -f deploy/docker/Dockerfile.web -t "ghcr.io/mahmoudazaid/kernector-web:${TAG_B}" .
fi

echo "==> Upgrade / recreate with $TAG_B (reuse volumes, current compose.yaml)"
export KERNECTOR_IMAGE_TAG="$TAG_B"
# Drop baseline override so candidate migrate matches checked-out compose.yaml.
rm -f "$MIGRATE_OVERRIDE"
compose_candidate up -d --pull missing --force-recreate
wait_http "http://127.0.0.1:${API_PORT}/health"
wait_http "http://127.0.0.1:${WEB_PORT}/api/healthz"
wait_http "http://127.0.0.1:${MCP_PORT}/healthz"

echo "==> Confirm persisted user/catalog/chroma"
confirm_persistence

echo "==> Migration failure blocks dependents and preserves data"
docker compose -p "$PROJECT" stop api mcp web
docker compose -p "$PROJECT" run --rm --no-deps \
  -e DOCUMENT_CATALOG_SQL_PATH=/data/catalog/catalog.sqlite \
  -e AUTH_SQL_PATH=/data/auth/auth.sqlite \
  api \
  python - <<'PY'
from pathlib import Path
from composition import load_runtime_settings

settings = load_runtime_settings()
path = settings.document_catalog.sql_path
assert path is not None
before = path.read_bytes()
Path("/tmp/before-bytes").write_bytes(before)
# Corrupt schema_version to an unsupported future version to force migrate failure.
import sqlite3
conn = sqlite3.connect(path)
conn.execute("UPDATE schema_version SET version = 999999")
conn.commit()
conn.close()
print("corrupted")
PY

set +e
docker compose -p "$PROJECT" run --rm --no-deps \
  -e DOCUMENT_CATALOG_SQL_PATH=/data/catalog/catalog.sqlite \
  -e AUTH_SQL_PATH=/data/auth/auth.sqlite \
  api python -m presentation.cli.migrate
migrate_status=$?
set -e
if [[ "$migrate_status" -eq 0 ]]; then
  echo "expected migrate failure" >&2
  exit 1
fi

docker compose -p "$PROJECT" run --rm --no-deps \
  -e DOCUMENT_CATALOG_SQL_PATH=/data/catalog/catalog.sqlite \
  -e AUTH_SQL_PATH=/data/auth/auth.sqlite \
  api \
  python - <<'PY'
import sqlite3
from composition import load_runtime_settings
from infrastructure.auth.sql_store import SqlAuthStore

settings = load_runtime_settings()
path = settings.document_catalog.sql_path
assert path is not None
# Future-schema refusal writes nothing; live data must survive.
assert path.exists()
conn = sqlite3.connect(path)
row = conn.execute("SELECT note FROM smoke_marker WHERE id = 1").fetchone()
conn.close()
assert row == ("persist-me",), row
user = SqlAuthStore(settings.auth.sql_path).get_user_by_username("smoke-user")
assert user is not None, "user wiped after migrate refusal"
print("failure preserved live data")
PY

echo "compose smoke passed"
