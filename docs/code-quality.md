# Code quality gates

Blocking lint, format, and type checks for Python and Web. These are tooling/CI
gates only — they do not change product runtime behavior.

## Naming

### Python (Ruff `N`)

- Modules, functions, and variables: `snake_case`
- Classes and exceptions: `PascalCase` (exceptions end with `Error`)
- Constants: `UPPER_SNAKE_CASE`
- Narrow per-file ignores exist only where frameworks force other names
  (FastAPI `Depends(...)` defaults, Google Drive API kwargs like `fileId`,
  deferred PascalCase imports in the Test Design facade, pytest naming)

### Web (ESLint `@typescript-eslint/naming-convention`)

- Types, interfaces, enums, classes, and React components: `PascalCase`
- Functions and ordinary variables: `camelCase`
- Constants may use `UPPER_CASE`
- Parameters: `camelCase`, leading `_` allowed for intentionally unused names
- Object properties, type properties, and imports are not casing-enforced
  (backend/OpenAPI fields may be `snake_case`)

## Local fix commands

From the repo root:

```bash
uv sync --frozen
uv run ruff check --fix .
uv run ruff format .
uv run pyright
uv run pytest
```

From `web/`:

```bash
npm ci
npm run format
npm run lint:ci
npm run typecheck
npm test
npm run build
```

## CI check commands (non-mutating)

Shared scripts (also used by `publish-images.yml`):

```bash
bash scripts/ci/python-quality.sh
# uv run ruff check --output-format=github .
# uv run ruff format --check .
# uv run pyright

bash scripts/ci/web-quality.sh
# npm run format:check
# npm run lint:ci
# npm run typecheck
```

CI never uses `--fix` or formatter write mode.

## Justified suppressions

Prefer fixing the code. Suppressions must be:

1. **Narrow** — one rule, one file or one line, never a package-wide silence
2. **Documented** — comment or `pyproject.toml` note explaining the framework/
   third-party constraint
3. **Reviewed** — do not add `# noqa`, `eslint-disable`, or `# type: ignore`
   merely to make CI green

Examples that already qualify:

- FastAPI dependency defaults (`B008` under `presentation/http/`)
- Google Drive client keyword names (`N803` for `fileId` / `mimeType`)
- Generated OpenAPI client types under `web/lib/api/generated/` (ESLint/Prettier ignore)
- Evidence trees under `test/fixtures/**` (not production or normal tests)
