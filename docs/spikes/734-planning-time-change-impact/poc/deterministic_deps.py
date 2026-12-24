"""Deterministic source-dependency extraction without Graphify (variant G6).

Walks Python and JavaScript files, records imports, Frappe registration hooks,
and ``frappe.call`` method names, then retrieves files by query-token overlap
and one-hop expansion. No repository is permanently excluded.
"""

from __future__ import annotations

import ast
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

_JS_IMPORT = re.compile(
    r"""(?:import\s+(?:.+?\s+from\s+)?|require\s*\(\s*)['"]([^'"]+)['"]""",
    re.MULTILINE,
)
_FRAPPE_CALL = re.compile(
    r"""frappe\.(?:call|xcall)\(\s*(?:['"]([^'"]+)['"]|\{[\s\S]{0,500}?['"]?method['"]?\s*:\s*['"]([^'"]+)['"])""",
    re.MULTILINE,
)
_TOKEN = re.compile(r"[A-Za-z0-9_]{3,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "are",
        "was",
        "were",
        "been",
        "have",
        "has",
        "had",
        "not",
        "but",
        "you",
        "all",
        "can",
        "will",
        "should",
        "when",
        "into",
        "over",
        "also",
        "than",
        "then",
        "them",
        "they",
        "their",
        "there",
        "which",
        "while",
        "where",
        "what",
        "who",
        "how",
        "any",
        "out",
        "use",
        "used",
        "using",
        "able",
        "about",
        "after",
        "before",
        "being",
        "each",
        "other",
        "into",
        "only",
        "same",
        "such",
        "via",
        "per",
        "its",
        "our",
        "new",
        "one",
        "two",
    }
)


@dataclass
class SourceFileRecord:
    """Indexed source file used by the deterministic extractor."""

    repository: str
    revision: str
    relpath: str
    abspath: Path
    tokens: set[str]
    imports: set[str] = field(default_factory=set)
    calls: set[str] = field(default_factory=set)
    symbols: set[str] = field(default_factory=set)


@dataclass
class DeterministicIndex:
    """In-memory deterministic dependency index."""

    files: list[SourceFileRecord]
    registrations: dict[str, set[str]]
    idf: dict[str, float]
    elapsed_ms: float
    file_count: int
    storage_bytes: int


def _tokens(text: str) -> set[str]:
    found = {tok.lower() for tok in _TOKEN.findall(text)}
    for token in list(found):
        found.update(part for part in token.split("_") if len(part) >= 3)
    return found


def _query_tokens(text: str) -> set[str]:
    return {token for token in _tokens(text) if token not in _STOPWORDS}


def _registration_values_for_query(
    registrations: dict[str, set[str]], query_tokens: set[str]
) -> set[str]:
    """Return registered paths whose doctype keys match the query tokens.

    Args:
        registrations (dict[str, set[str]]): Hook registration map.
        query_tokens (set[str]): Query tokens.

    Returns:
        set[str]: Registered file paths and basenames.
    """
    matched: set[str] = set()
    for key, values in registrations.items():
        key_name = str(key).rsplit(":", 1)[-1]
        if key_name == "*" or _doctype_matches_query(key_name, query_tokens):
            matched.update(values)
    return matched


def _frappe_call_methods(source: str) -> set[str]:
    """Extract dotted method names from string and object ``frappe.call`` forms.

    Args:
        source (str): JavaScript or Python source text.

    Returns:
        set[str]: Recovered method identifiers.
    """
    found: set[str] = set()
    for match in _FRAPPE_CALL.finditer(source):
        method = match.group(1) or match.group(2)
        if method:
            found.add(method)
    return found


def _split_name_tokens(name: str) -> set[str]:
    """Return underscore-split name tokens without the joined identifier.

    Args:
        name (str): File stem or doctype folder name.

    Returns:
        set[str]: Split tokens of length three or more.
    """
    return {token for token in _tokens(name) if "_" not in token}


def _is_canonical_doctype_controller(record: SourceFileRecord) -> bool:
    """Return True when a Python file is the doctype folder controller.

    Args:
        record (SourceFileRecord): Indexed source file.

    Returns:
        bool: True for ``doctype/<name>/<name>.py`` controllers.
    """
    if not record.relpath.endswith(".py"):
        return False
    doctype = _doctype_name(record.relpath)
    return bool(doctype and Path(record.relpath).stem == doctype)


def _python_symbols(source: str) -> set[str]:
    found: set[str] = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name.lower())
    return found


def _python_imports(source: str) -> set[str]:
    found: set[str] = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
            found.add(node.module.replace(".", "/"))
    return found


def _hooks_registrations(source: str) -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return mapping

    def _paths(value: Any) -> set[str]:
        if isinstance(value, str) and value.strip():
            rel = value.strip().lstrip("/")
            if rel.startswith("assets/"):
                parts = rel.split("/")
                if len(parts) >= 3 and parts[2] == "js":
                    rel = "public/js/" + "/".join(parts[3:])
            return {rel, Path(rel).name}
        if isinstance(value, (list, tuple)):
            out: set[str] = set()
            for item in value:
                out |= _paths(item)
            return out
        return set()

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if not names:
            continue
        try:
            literal = ast.literal_eval(node.value)
        except (ValueError, TypeError):
            continue
        if any(name in {"app_include_js", "doctype_js", "doctype_list_js"} for name in names):
            if isinstance(literal, dict):
                for key, value in literal.items():
                    mapping.setdefault(str(key), set()).update(_paths(value))
            else:
                mapping.setdefault("*", set()).update(_paths(literal))
    return mapping


def index_source_roots(
    roots: dict[str, Path],
    *,
    revisions: dict[str, str] | None = None,
) -> DeterministicIndex:
    """Index Python and JavaScript files under each repository root.

    Args:
        roots (dict[str, Path]): Repository id to source root.
        revisions (dict[str, str] | None): Optional repository revisions.

    Returns:
        DeterministicIndex: Files, registrations, and indexing metrics.
    """
    started = time.perf_counter()
    files: list[SourceFileRecord] = []
    registrations: dict[str, set[str]] = {}
    storage = 0
    revs = revisions or {}
    for repo_id, root in roots.items():
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in {".py", ".js"} or not path.is_file():
                continue
            if any(part in {".git", "node_modules", "__pycache__"} for part in path.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            storage += path.stat().st_size
            rel = path.relative_to(root).as_posix()
            record = SourceFileRecord(
                repository=repo_id,
                revision=revs.get(repo_id, ""),
                relpath=rel,
                abspath=path,
                tokens=(
                    _tokens(rel) | _tokens(path.stem) | _tokens(text[:4000]) | _python_symbols(text)
                    if path.suffix == ".py"
                    else _tokens(rel) | _tokens(path.stem) | _tokens(text[:4000])
                ),
                imports=_python_imports(text) if path.suffix == ".py" else set(_JS_IMPORT.findall(text)),
                calls=_frappe_call_methods(text),
                symbols=_python_symbols(text) if path.suffix == ".py" else set(),
            )
            files.append(record)
            if path.name == "hooks.py":
                for key, values in _hooks_registrations(text).items():
                    registrations.setdefault(f"{repo_id}:{key}", set()).update(values)
                    registrations.setdefault(key, set()).update(values)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    document_frequency: dict[str, int] = {}
    for record in files:
        for token in record.tokens:
            document_frequency[token] = document_frequency.get(token, 0) + 1
    total = max(1, len(files))
    idf = {
        token: math.log((1.0 + total) / (1.0 + freq)) + 1.0
        for token, freq in document_frequency.items()
    }
    return DeterministicIndex(
        files=files,
        registrations=registrations,
        idf=idf,
        elapsed_ms=elapsed_ms,
        file_count=len(files),
        storage_bytes=storage,
    )


def _is_test_file(relpath: str) -> bool:
    name = Path(relpath).name.lower()
    parts = {part.lower() for part in Path(relpath).parts}
    return name.startswith("test_") or name.endswith("_test.py") or "tests" in parts


def _score_record(
    record: SourceFileRecord,
    query_tokens: set[str],
    idf: dict[str, float],
) -> float:
    path_tokens = _tokens(record.relpath) | _tokens(Path(record.relpath).stem)
    score = 0.0
    for token in query_tokens:
        weight = idf.get(token, 1.0)
        if token in path_tokens:
            score += 3.0 * weight
        elif token in record.tokens:
            score += weight
    return score


def _prefixed_path(record: SourceFileRecord) -> str:
    if record.relpath.startswith(record.repository + "/"):
        return record.relpath
    return f"{record.repository}/{record.relpath}"


def _doctype_name(relpath: str) -> str | None:
    """Return the Frappe doctype folder name from a source path.

    Args:
        relpath (str): Repository-relative path.

    Returns:
        str | None: Doctype folder name when the path is under ``doctype/``.
    """
    parts = Path(relpath).parts
    if "doctype" not in parts:
        return None
    index = parts.index("doctype")
    if index + 1 >= len(parts):
        return None
    return parts[index + 1]


def _doctype_matches_query(doctype: str, query_tokens: set[str]) -> bool:
    """Return True when query tokens identify a doctype folder.

    Args:
        doctype (str): Doctype folder name.
        query_tokens (set[str]): Query tokens.

    Returns:
        bool: True when the doctype name is fully covered, shares two tokens,
        or a short query shares one doctype-name token.
    """
    name_tokens = _tokens(doctype)
    overlap = name_tokens & query_tokens
    if not name_tokens or not overlap:
        return False
    if name_tokens <= query_tokens or len(overlap) >= 2:
        return True
    return len(query_tokens) <= 2


def _per_repo_cap(limit: int, repositories: set[str]) -> int:
    """Return a per-repository window cap that still fills a single-repo set.

    Args:
        limit (int): Maximum files for the window.
        repositories (set[str]): Repositories present in the candidate set.

    Returns:
        int: Per-repository cap, or ``limit`` when only one repository remains.
    """
    count = len(repositories)
    if count <= 1:
        return limit
    return max(2, (limit + count - 1) // count)


def _recover_record(
    record: SourceFileRecord,
    *,
    extras: list[SourceFileRecord],
    selected_paths: set[tuple[str, str]],
    recovered: set[tuple[str, str]],
) -> None:
    """Add a recovered file to the expansion set.

    Args:
        record (SourceFileRecord): File to recover.
        extras (list[SourceFileRecord]): Expansion list.
        selected_paths (set[tuple[str, str]]): Already selected identities.
        recovered (set[tuple[str, str]]): Recovered identities.
    """
    key = (record.repository, record.relpath)
    recovered.add(key)
    if key not in selected_paths:
        extras.append(record)
        selected_paths.add(key)


def _rank_retrieved(
    unique: list[SourceFileRecord],
    *,
    recovered: set[tuple[str, str]],
    lexical_seed: list[SourceFileRecord],
    query_tokens: set[str],
    idf: dict[str, float],
    max_files: int,
    max_retrieve: int,
) -> tuple[list[SourceFileRecord], list[SourceFileRecord]]:
    """Rank retrieved files without dropping high lexical hits.

    Recovered hooks files are pinned first. Remaining recovered files keep a
    reserved budget, then lexical seed files fill the window so high lexical hits
    are not crowded out.

    Args:
        unique (list[SourceFileRecord]): Deduplicated candidate files.
        recovered (set[tuple[str, str]]): Recovered repository/path identities.
        lexical_seed (list[SourceFileRecord]): Top lexical files before expansion.
        query_tokens (set[str]): Query tokens.
        idf (dict[str, float]): Inverse document frequency weights.
        max_files (int): Maximum selected files.
        max_retrieve (int): Maximum retrieved files.

    Returns:
        tuple[list[SourceFileRecord], list[SourceFileRecord]]: Retrieved and selected files.
    """
    window = max(max_retrieve, max_files)

    def score_of(record: SourceFileRecord) -> float:
        return _score_record(record, query_tokens, idf)

    def sort_key(record: SourceFileRecord) -> tuple[float, str]:
        return (-score_of(record), record.relpath)

    def name_rank(record: SourceFileRecord) -> tuple[int, int, float, str]:
        name = _doctype_name(record.relpath) or Path(record.relpath).stem
        tokens = _split_name_tokens(name)
        overlap = len(tokens & query_tokens)
        unmatched = len(tokens - query_tokens)
        return (-overlap, unmatched, -score_of(record), record.relpath)

    recovered_records = [
        record for record in unique if (record.repository, record.relpath) in recovered
    ]
    other_records = [
        record for record in unique if (record.repository, record.relpath) not in recovered
    ]
    recovered_records.sort(key=sort_key)
    other_records.sort(key=sort_key)
    recovered_hooks = [
        record for record in recovered_records if Path(record.relpath).name == "hooks.py"
    ]
    recovered_js = [
        record
        for record in recovered_records
        if record.relpath.endswith(".js")
        and (
            (
                _split_name_tokens(Path(record.relpath).stem) <= query_tokens
                and _split_name_tokens(Path(record.relpath).stem)
            )
            or _doctype_matches_query(Path(record.relpath).stem, query_tokens)
        )
    ]
    recovered_js.sort(key=name_rank)
    recovered_js_stems = {Path(record.relpath).stem for record in recovered_js}
    sibling_controllers = [
        record
        for record in recovered_records
        if _is_canonical_doctype_controller(record)
        and any(
            Path(record.relpath).stem == stem or Path(record.relpath).stem.endswith("_" + stem)
            for stem in recovered_js_stems
        )
    ]
    sibling_ids = {(record.repository, record.relpath) for record in sibling_controllers}
    recovered_controllers = [
        record
        for record in recovered_records
        if Path(record.relpath).name != "hooks.py"
        and _is_canonical_doctype_controller(record)
        and _doctype_matches_query(_doctype_name(record.relpath) or "", query_tokens)
        and (record.repository, record.relpath) not in sibling_ids
    ]
    sibling_controllers.sort(key=name_rank)
    recovered_controllers.sort(key=name_rank)
    recovered_controllers = sibling_controllers + recovered_controllers
    pinned_ids = {(record.repository, record.relpath) for record in recovered_js}
    pinned_ids.update((record.repository, record.relpath) for record in recovered_controllers)
    recovered_rest = [
        record
        for record in recovered_records
        if Path(record.relpath).name != "hooks.py"
        and (record.repository, record.relpath) not in pinned_ids
    ]
    recovered_rest.sort(
        key=lambda record: (Path(record.relpath).name == "__init__.py", *sort_key(record))
    )
    repositories = {record.repository for record in unique}
    seed_reserve = min(len(lexical_seed), max(4, window // 4), window)
    recovered_budget = min(window, max(len(recovered_hooks), window - seed_reserve))
    retrieved: list[SourceFileRecord] = []
    seen: set[tuple[str, str]] = set()

    retrieve_repo_cap = _per_repo_cap(window, repositories)
    retrieve_repo_counts: dict[str, int] = {}

    def add(record: SourceFileRecord, *, enforce_cap: bool = True) -> None:
        key = (record.repository, record.relpath)
        if key in seen or len(retrieved) >= window:
            return
        if enforce_cap and retrieve_repo_counts.get(record.repository, 0) >= retrieve_repo_cap:
            return
        retrieved.append(record)
        seen.add(key)
        retrieve_repo_counts[record.repository] = retrieve_repo_counts.get(record.repository, 0) + 1

    interleaved: list[SourceFileRecord] = []
    pinned_pairs = max(len(recovered_controllers), len(recovered_js))
    for index in range(pinned_pairs):
        if index < len(recovered_controllers):
            interleaved.append(recovered_controllers[index])
        if index < len(recovered_js):
            interleaved.append(recovered_js[index])
    retrieve_pin_quota = max(len(recovered_hooks) + 2, window // 2)
    for record in recovered_hooks:
        add(record)
    for record in interleaved:
        if len(retrieved) >= retrieve_pin_quota:
            break
        add(record)
    for record in recovered_rest:
        if len(retrieved) >= recovered_budget:
            break
        add(record)
    for record in lexical_seed:
        add(record)
    for record in recovered_rest:
        add(record)
    for record in interleaved:
        add(record)
    for record in other_records:
        add(record)
    for record in recovered_hooks + interleaved + recovered_rest + lexical_seed + other_records:
        add(record, enforce_cap=False)
    selected: list[SourceFileRecord] = []
    selected_seen: set[tuple[str, str]] = set()
    pin_quota = max(len(recovered_hooks) + 2, max_files // 2)
    selected_repo_cap = _per_repo_cap(max_files, {record.repository for record in retrieved})
    selected_repo_counts: dict[str, int] = {}

    def add_selected(record: SourceFileRecord, *, enforce_cap: bool = True) -> None:
        key = (record.repository, record.relpath)
        if key in selected_seen or key not in seen or len(selected) >= max_files:
            return
        if enforce_cap and selected_repo_counts.get(record.repository, 0) >= selected_repo_cap:
            return
        selected.append(record)
        selected_seen.add(key)
        selected_repo_counts[record.repository] = selected_repo_counts.get(record.repository, 0) + 1

    for record in recovered_hooks:
        add_selected(record)
    for record in interleaved:
        if len(selected) >= pin_quota:
            break
        add_selected(record)
    for record in recovered_rest:
        add_selected(record)
    for record in lexical_seed:
        add_selected(record)
    for record in interleaved:
        add_selected(record)
    for record in other_records:
        add_selected(record)
    for record in recovered_hooks + interleaved + recovered_rest + lexical_seed + other_records:
        add_selected(record, enforce_cap=False)
    return retrieved, selected


def retrieve_deterministic(
    index: DeterministicIndex,
    query: str,
    *,
    max_files: int = 40,
    max_retrieve: int = 80,
) -> dict[str, Any]:
    """Retrieve files by token overlap and one-hop dependency expansion.

    Args:
        index (DeterministicIndex): Prebuilt source index.
        query (str): Case query text.
        max_files (int): Maximum selected files after ranking.
        max_retrieve (int): Maximum retrieved files before selection.

    Returns:
        dict[str, Any]: Ranked files, expansion provenance, and latency.
    """
    started = time.perf_counter()
    query_tokens = _query_tokens(query)
    include_tests = "test" in query_tokens
    scored: list[tuple[float, SourceFileRecord]] = []
    for record in index.files:
        if not include_tests and _is_test_file(record.relpath):
            continue
        score = _score_record(record, query_tokens, index.idf)
        if score > 0:
            scored.append((score, record))
    scored.sort(key=lambda item: (-item[0], item[1].relpath))
    seed_limit = max(12, max_files)
    selected = [record for _score, record in scored[:seed_limit]]
    lexical_seed = list(selected)
    selected_paths = {(item.repository, item.relpath) for item in selected}
    extras: list[SourceFileRecord] = []
    recovered: set[tuple[str, str]] = set()
    by_name: dict[str, list[SourceFileRecord]] = {}
    by_stem: dict[tuple[str, str], list[SourceFileRecord]] = {}
    for record in index.files:
        if not include_tests and _is_test_file(record.relpath):
            continue
        by_name.setdefault(Path(record.relpath).name, []).append(record)
        by_name.setdefault(record.relpath, []).append(record)
        if record.relpath.endswith(".py"):
            by_stem.setdefault((record.repository, Path(record.relpath).stem), []).append(record)
    registered_paths = _registration_values_for_query(index.registrations, query_tokens)
    recovered_repos: set[str] = set()
    for registered in registered_paths:
        for candidate in by_name.get(Path(registered).name, []) + by_name.get(registered, []):
            key = (candidate.repository, candidate.relpath)
            recovered.add(key)
            recovered_repos.add(candidate.repository)
            if key not in selected_paths:
                extras.append(candidate)
                selected_paths.add(key)
    if recovered_repos:
        for candidate in index.files:
            if candidate.repository in recovered_repos and Path(candidate.relpath).name == "hooks.py":
                ident = (candidate.repository, candidate.relpath)
                recovered.add(ident)
                if ident not in selected_paths:
                    extras.append(candidate)
                    selected_paths.add(ident)
    matched_doctypes: set[tuple[str, str]] = set()
    for record in index.files:
        if not include_tests and _is_test_file(record.relpath):
            continue
        doctype = _doctype_name(record.relpath)
        if doctype and _doctype_matches_query(doctype, query_tokens):
            if Path(record.relpath).name == "__init__.py" and "init" not in query_tokens:
                continue
            matched_doctypes.add((record.repository, doctype))
            _recover_record(
                record,
                extras=extras,
                selected_paths=selected_paths,
                recovered=recovered,
            )
            recovered_repos.add(record.repository)
    if matched_doctypes:
        for candidate in index.files:
            if candidate.repository in {repo for repo, _name in matched_doctypes} and Path(
                candidate.relpath
            ).name == "hooks.py":
                _recover_record(
                    candidate,
                    extras=extras,
                    selected_paths=selected_paths,
                    recovered=recovered,
                )
    for record in list(selected) + list(extras):
        registered_paths.update(index.registrations.get(record.relpath, set()))
        for imported in record.imports:
            for candidate in by_name.get(Path(imported).name, []) + by_name.get(imported, []):
                key = (candidate.repository, candidate.relpath)
                if key not in selected_paths:
                    extras.append(candidate)
                    selected_paths.add(key)
        if record.relpath.endswith(".js"):
            stem = Path(record.relpath).stem
            sibling_candidates = list(by_stem.get((record.repository, stem), []))
            for (repo, candidate_stem), records in by_stem.items():
                if repo == record.repository and candidate_stem.endswith("_" + stem):
                    sibling_candidates.extend(records)
            for candidate in sibling_candidates:
                _recover_record(
                    candidate,
                    extras=extras,
                    selected_paths=selected_paths,
                    recovered=recovered,
                )
        for call in record.calls:
            parts = call.split(".")
            tail = parts[-1].lower() if parts else ""
            module = parts[-2].lower() if len(parts) >= 2 else ""
            if not tail:
                continue
            for candidate in index.files:
                if not include_tests and _is_test_file(candidate.relpath):
                    continue
                if not candidate.relpath.endswith(".py"):
                    continue
                path_hit = tail in _tokens(candidate.relpath) or tail in _tokens(
                    Path(candidate.relpath).stem
                )
                symbol_hit = tail in {item.lower() for item in candidate.symbols}
                api_hit = module == "api" and Path(candidate.relpath).name == "api.py"
                if not (path_hit or symbol_hit or api_hit):
                    continue
                if module == "api" and candidate.repository != record.repository:
                    continue
                key = (candidate.repository, candidate.relpath)
                if key not in selected_paths:
                    extras.append(candidate)
                    selected_paths.add(key)
                if api_hit or symbol_hit:
                    recovered.add(key)
        for registered in registered_paths:
            for candidate in by_name.get(Path(registered).name, []) + by_name.get(registered, []):
                key = (candidate.repository, candidate.relpath)
                recovered.add(key)
                if key not in selected_paths:
                    extras.append(candidate)
                    selected_paths.add(key)
        if Path(record.relpath).name == "hooks.py":
            continue
        for _key, values in index.registrations.items():
            if Path(record.relpath).name in values or record.relpath in values:
                repo = record.repository
                for candidate in index.files:
                    if candidate.repository == repo and Path(candidate.relpath).name == "hooks.py":
                        ident = (candidate.repository, candidate.relpath)
                        recovered.add(ident)
                        if ident not in selected_paths:
                            extras.append(candidate)
                            selected_paths.add(ident)
    combined = selected + extras
    unique: list[SourceFileRecord] = []
    seen: set[tuple[str, str]] = set()
    for record in combined:
        key = (record.repository, record.relpath)
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    retrieved, selected = _rank_retrieved(
        unique,
        recovered=recovered,
        lexical_seed=lexical_seed,
        query_tokens=query_tokens,
        idf=index.idf,
        max_files=max_files,
        max_retrieve=max_retrieve,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    retrieved_files = [_prefixed_path(item) for item in retrieved]
    selected_files = [_prefixed_path(item) for item in selected]
    return {
        "unique_source_files": retrieved_files,
        "selected_source_files": selected_files,
        "hit_count": len(retrieved),
        "selected_hit_count": len(selected),
        "discarded_by_selection_count": max(0, len(retrieved) - len(selected)),
        "elapsed_ms": round(elapsed_ms, 1),
        "hits": [
            {
                "label": Path(item.relpath).name,
                "source_file": _prefixed_path(item),
                "location": "L1",
                "repo_id": item.repository,
                "origin": "deterministic",
                "relation": "token_or_dependency",
                "command": "deterministic_deps.retrieve",
            }
            for item in retrieved
        ],
    }


def iter_indexed_files(index: DeterministicIndex) -> Iterable[SourceFileRecord]:
    """Yield indexed files.

    Args:
        index (DeterministicIndex): Source index.

    Returns:
        Iterable[SourceFileRecord]: Indexed files.
    """
    return index.files
