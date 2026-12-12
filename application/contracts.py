"""Typed request/response contracts for core use cases.

UI-agnostic DTOs shared by HTTP and other presentation clients. Domain entities
are reused; prompt bodies and analysis-specific outputs stay out of scope.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from application.citations.location import (
    EvidenceLocation,
    require_evidence_location,
)
from application.citations.navigation import (
    CitationNavigation,
    require_citation_navigation,
)
from application.citations.parent import (
    ParentSourceReference,
    require_parent_source_reference,
)
from application.errors import ApplicationValidationError
from application.response_style_policy import ResponseStyle
from domain.knowledge import ScoredChunk, SourceDocument, SourceReference
from domain.models import AskResult, Message, Usage

_MAX_CITATION_TITLE = 512
_MAX_CITATION_URI = 2048
_MAX_SOURCE_REVISION = 256

_RESPONSE_STYLE_CHOICES = ", ".join(
    sorted(style.value for style in ResponseStyle)
)


def _require_text(value: object, field_name: str) -> str:
    """Reject anything that is not a non-blank string.

    The type check runs before the blankness check so a wrong type is reported
    as a wrong type. Fusing the two would report every rejection as "must be
    non-empty", which is false for an ``int`` and hides what actually arrived.

    Args:
        value (object): Candidate field value.
        field_name (str): Name used in the error message.

    Returns:
        str: The validated string.

    Raises:
        ApplicationValidationError: If ``value`` is blank or not a string.
    """
    if not isinstance(value, str):
        raise ApplicationValidationError(
            f"{field_name} must be a non-empty string, got {type(value).__name__}"
        )
    if not value.strip():
        raise ApplicationValidationError(f"{field_name} must be non-empty")
    return value


def _require_sequence(value: object, field_name: str) -> Sequence[object]:
    """Reject non-sequence collections (and strings/bytes).

    Args:
        value (object): Candidate collection.
        field_name (str): Name used in the error message.

    Returns:
        Sequence[object]: The validated sequence.

    Raises:
        ApplicationValidationError: If ``value`` is not a proper sequence.
    """
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ApplicationValidationError(
            f"{field_name} must be a sequence, got {type(value).__name__}"
        )
    return value


def _require_chunk_index(value: object) -> None:
    """Reject invalid optional citation chunk indexes.

    Args:
        value (object): Candidate ``chunk_index`` (``None`` is allowed).

    Raises:
        ApplicationValidationError: If set and not a non-negative ``int``.
    """
    if value is None:
        return
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApplicationValidationError(
            f"chunk_index must be a non-negative integer, "
            f"got {type(value).__name__}"
        )
    if value < 0:
        raise ApplicationValidationError(
            f"chunk_index must be a non-negative integer, got {value}"
        )


def _require_retrieval_limit(value: object) -> None:
    """Reject invalid optional retrieval limits.

    Args:
        value (object): Candidate ``retrieval_limit`` (``None`` is allowed).

    Raises:
        ApplicationValidationError: If set and not a positive ``int``.
    """
    if value is None:
        return
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApplicationValidationError(
            f"retrieval_limit must be a positive integer, "
            f"got {type(value).__name__}"
        )
    if value <= 0:
        raise ApplicationValidationError(
            f"retrieval_limit must be a positive integer, got {value}"
        )


def _require_positive_retrieval_limit(value: object) -> int:
    """Reject missing or invalid required retrieval limits.

    Args:
        value (object): Candidate ``retrieval_limit``.

    Returns:
        int: The validated positive limit.

    Raises:
        ApplicationValidationError: If not a positive ``int``.
    """
    _require_retrieval_limit(value)
    if value is None:
        raise ApplicationValidationError(
            f"retrieval_limit must be a positive integer, "
            f"got {type(value).__name__}"
        )
    return value


def _require_metadata_filters(
    value: object,
) -> dict[str, str] | None:
    """Validate and copy an optional opaque metadata filter map.

    Args:
        value (object): Candidate ``metadata_filters`` (``None`` is allowed).

    Returns:
        dict[str, str] | None: A plain copy, or ``None`` when absent.

    Raises:
        ApplicationValidationError: If not a string-to-string mapping.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ApplicationValidationError(
            f"metadata_filters must be a mapping, "
            f"got {type(value).__name__}"
        )
    for key, filter_value in value.items():
        if not isinstance(key, str):
            raise ApplicationValidationError(
                f"metadata_filters keys must be non-blank strings, "
                f"got {type(key).__name__}"
            )
        if not key.strip():
            raise ApplicationValidationError(
                "metadata_filters keys must be non-blank strings, got blank str"
            )
        if not isinstance(filter_value, str):
            raise ApplicationValidationError(
                f"metadata_filters values must be strings, "
                f"got {type(filter_value).__name__}"
            )
    return dict(value)


def _require_chunk_count(value: object) -> None:
    """Reject invalid ingest chunk counts.

    Args:
        value (object): Candidate ``chunk_count``.

    Raises:
        ApplicationValidationError: If not a non-negative ``int``.
    """
    _require_chunk_count_field(value, "chunk_count")


def _require_chunk_count_field(value: object, field_name: str) -> None:
    """Reject invalid non-negative integer count fields."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApplicationValidationError(
            f"{field_name} must be a non-negative integer, "
            f"got {type(value).__name__}"
        )
    if value < 0:
        raise ApplicationValidationError(
            f"{field_name} must be a non-negative integer, got {value}"
        )


def _require_optional_bounded_text(
    value: object, field_name: str, *, max_length: int
) -> None:
    """Reject non-None values that are not non-blank strings within *max_length*."""
    if value is None:
        return
    text = _require_text(value, field_name)
    if len(text) > max_length:
        raise ApplicationValidationError(
            f"{field_name} must be at most {max_length} characters, "
            f"got {len(text)}"
        )


def _validate_citation_navigation(
    navigation: CitationNavigation, canonical_uri: str | None
) -> None:
    """Apply ADR 0020 D6 URI cross-field rules against the citation URI."""
    if navigation.status == "available":
        if canonical_uri is None or not str(canonical_uri).strip():
            raise ApplicationValidationError(
                "canonical_uri is required when navigation status is available"
            )


@dataclass(frozen=True, slots=True)
class Citation:
    """A provenance pointer suitable for RAG answers.

    Attributes:
        reference (SourceReference): Domain source the citation points at.
        quote (str | None): Optional excerpt shown alongside the citation.
        chunk_index (int | None): Optional non-negative chunk index.
        workspace_id (str | None): Stamped on cross-workspace citations (#497).
        workspace_name (str | None): Server never trusts a caller-supplied name;
            cross-workspace path emits ``None`` (UI falls back to id).
        title (str | None): Trusted display title (ADR 0020); never LLM-inferred.
        canonical_uri (str | None): Opaque open URI; no scheme allowlist here.
        location (EvidenceLocation | None): At most one precise location.
        source_revision (str | None): Opaque revision / fingerprint token.
        parent_source (ParentSourceReference | None): Optional parent fallback.
        navigation (CitationNavigation | None): Structural openability status.
    """

    reference: SourceReference
    quote: str | None = None
    chunk_index: int | None = None
    workspace_id: str | None = None
    workspace_name: str | None = None
    title: str | None = field(default=None, kw_only=True)
    canonical_uri: str | None = field(default=None, kw_only=True)
    location: EvidenceLocation | None = field(default=None, kw_only=True)
    source_revision: str | None = field(default=None, kw_only=True)
    parent_source: ParentSourceReference | None = field(
        default=None, kw_only=True
    )
    navigation: CitationNavigation | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        if not isinstance(self.reference, SourceReference):
            raise ApplicationValidationError(
                f"reference must be a SourceReference, "
                f"got {type(self.reference).__name__}"
            )
        if self.quote is not None:
            _require_text(self.quote, "quote")
        _require_chunk_index(self.chunk_index)
        if self.workspace_id is not None:
            _require_text(self.workspace_id, "workspace_id")
        if self.workspace_name is not None:
            _require_text(self.workspace_name, "workspace_name")
        _require_optional_bounded_text(
            self.title, "title", max_length=_MAX_CITATION_TITLE
        )
        _require_optional_bounded_text(
            self.canonical_uri, "canonical_uri", max_length=_MAX_CITATION_URI
        )
        if self.location is not None:
            require_evidence_location(self.location, "location")
        _require_optional_bounded_text(
            self.source_revision,
            "source_revision",
            max_length=_MAX_SOURCE_REVISION,
        )
        if self.parent_source is not None:
            require_parent_source_reference(self.parent_source, "parent_source")
        if self.navigation is not None:
            navigation = require_citation_navigation(
                self.navigation, "navigation"
            )
            _validate_citation_navigation(navigation, self.canonical_uri)


@dataclass(frozen=True, slots=True, kw_only=True)
class AskRequest:
    """Input for a prompt-selected ask/analyze use case.

    Keyword-only. ``prompt_key`` became optional while ``query`` stayed
    required, which under positional construction would have let the two swap
    silently — both are non-blank strings, so no validation could catch it.
    Keyword-only construction removes that class of error outright and keeps
    ``query`` genuinely required rather than defaulted to a blank sentinel.

    Attributes:
        query (str): User question or analysis input.
        prompt_key (str | None): Optional identifier of a selected task prompt.
            ``None`` means general grounded chat with no task template.
        grounding_references (Sequence[SourceReference]): Optional provenance
            identifiers supplied by callers or domain packs; the generic
            contract does not interpret their business meaning. Reserved: no
            current use case narrows retrieval with them.
        history (Sequence[Message]): Prior conversation turns.
        retrieval_limit (int | None): Optional positive limit for retrieval.
        conversation_id (str | None): Optional client conversation id for
            short-term agent thread memory. Workspace scoping is server-bound.
        response_style: Optional allowlisted response-style preset
            (``formal`` / ``friendly`` / ``concise``). ``None`` means Default
            (no style instruction). Affects wording/length only.
    """

    query: str
    prompt_key: str | None = None
    grounding_references: Sequence[SourceReference] = ()
    history: Sequence[Message] = ()
    retrieval_limit: int | None = None
    conversation_id: str | None = None
    response_style: ResponseStyle | None = None

    def __post_init__(self) -> None:
        if self.prompt_key is not None:
            _require_text(self.prompt_key, "prompt_key")
        _require_text(self.query, "query")
        grounding_references = _require_sequence(
            self.grounding_references, "grounding_references"
        )
        for index, item in enumerate(grounding_references):
            if not isinstance(item, SourceReference):
                raise ApplicationValidationError(
                    f"grounding_references[{index}] must be a SourceReference, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "grounding_references", tuple(grounding_references))
        history = _require_sequence(self.history, "history")
        for index, item in enumerate(history):
            if not isinstance(item, Message):
                raise ApplicationValidationError(
                    f"history[{index}] must be a Message, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "history", tuple(history))
        _require_retrieval_limit(self.retrieval_limit)
        if self.conversation_id is not None:
            from application.thread_memory import require_conversation_id

            object.__setattr__(
                self,
                "conversation_id",
                require_conversation_id(self.conversation_id),
            )
        if self.response_style is not None and not isinstance(
            self.response_style, ResponseStyle
        ):
            raise ApplicationValidationError(
                "response_style must be a ResponseStyle, "
                f"got {type(self.response_style).__name__}"
            )


@dataclass(frozen=True, slots=True)
class RunMeta:
    """Safe execution metadata for one ask / tool / analysis turn.

    Deliberately carries no answer, query, chunk, or tool-payload text.
    ``AskResponse.answer`` remains the single source of the reply; this type is
    the shared observability contract for logs and UI.

    Attributes:
        model (str | None): Model the adapter actually invoked.
        latency_ms (int | None): Wall-clock duration of the call.
        usage (Usage | None): Token counts and cost, when the provider reports.
        settings (Mapping[str, object]): Generation settings that were applied,
            after the domain allowlist filtered them.
        request_id (str | None): Correlation id for the turn.
        outcome (str | None): ``success``, ``insufficient``, or ``error``.
        hit_count (int | None): Retrieval hits used as evidence.
        query_rewritten (bool | None): Whether rewrite changed the query string.
        citation_count (int | None): Number of citations on the ask response.
        pack (str | None): Pack identifier when a pack routed the turn.
        path (str | None): Route label (``rag``, ``tools``, ``task_prompt``,
            ``analysis``).
        prompt_key (str | None): Selected task prompt key, when any.
        source_type (str | None): Sorted unique source types from hits.
        tools (Sequence[str]): Invoked tool **names** only.
        error_type (str | None): Exception type name on failure — never the
            exception message.
        response_style (str | None): Allowlisted wording preset applied for
            this turn (``formal`` / ``friendly`` / ``concise``), when any.
        intent (str | None): Routing kind when a turn router decided the path
            (``tool_workflow`` / ``clarification`` / ``grounded_answer`` /
            ``general_answer``).
        routing_confidence (float | None): Fixed heuristic routing score
            (not a calibrated probability).
        ambiguous (bool | None): Whether routing treated the turn as ambiguous.
        provider (str | None): Effective LLM provider for the turn
            (``openrouter`` / ``ollama``), when stamped by composition.
    """

    model: str | None = None
    latency_ms: int | None = None
    usage: Usage | None = None
    settings: Mapping[str, object] = field(default_factory=dict)
    request_id: str | None = None
    outcome: str | None = None
    hit_count: int | None = None
    query_rewritten: bool | None = None
    citation_count: int | None = None
    pack: str | None = None
    path: str | None = None
    prompt_key: str | None = None
    source_type: str | None = None
    tools: Sequence[str] = ()
    error_type: str | None = None
    response_style: str | None = None
    intent: str | None = None
    routing_confidence: float | None = None
    ambiguous: bool | None = None
    provider: str | None = None

    def __post_init__(self) -> None:
        if self.model is not None:
            _require_text(self.model, "model")
        if self.latency_ms is not None:
            if not isinstance(self.latency_ms, int) or isinstance(
                self.latency_ms, bool
            ):
                raise ApplicationValidationError(
                    f"latency_ms must be a non-negative integer, "
                    f"got {type(self.latency_ms).__name__}"
                )
            if self.latency_ms < 0:
                raise ApplicationValidationError(
                    f"latency_ms must be a non-negative integer, "
                    f"got {self.latency_ms}"
                )
        if self.usage is not None and not isinstance(self.usage, Usage):
            raise ApplicationValidationError(
                f"usage must be a Usage, got {type(self.usage).__name__}"
            )
        if not isinstance(self.settings, Mapping):
            raise ApplicationValidationError(
                f"settings must be a mapping, "
                f"got {type(self.settings).__name__}"
            )
        object.__setattr__(self, "settings", dict(self.settings))
        for name in (
            "request_id",
            "outcome",
            "pack",
            "path",
            "prompt_key",
            "source_type",
            "error_type",
            "intent",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_text(value, name)
        if self.intent is not None:
            allowed_intents = {
                "tool_workflow",
                "clarification",
                "grounded_answer",
                "general_answer",
            }
            if self.intent not in allowed_intents:
                raise ApplicationValidationError(
                    "intent is not an allowlisted routing kind"
                )
        if self.routing_confidence is not None:
            if not isinstance(self.routing_confidence, float) or isinstance(
                self.routing_confidence, bool
            ):
                raise ApplicationValidationError(
                    "routing_confidence must be a float, "
                    f"got {type(self.routing_confidence).__name__}"
                )
            if not 0.0 <= self.routing_confidence <= 1.0:
                raise ApplicationValidationError(
                    "routing_confidence must be between 0 and 1"
                )
        if self.ambiguous is not None and not isinstance(self.ambiguous, bool):
            raise ApplicationValidationError(
                f"ambiguous must be a bool, got {type(self.ambiguous).__name__}"
            )
        if self.provider is not None:
            _require_text(self.provider, "provider")
            if self.provider not in ("openrouter", "ollama"):
                raise ApplicationValidationError(
                    "provider must be one of ['ollama', 'openrouter']"
                )
        if self.response_style is not None:
            _require_text(self.response_style, "response_style")
            try:
                ResponseStyle(self.response_style)
            except ValueError as error:
                raise ApplicationValidationError(
                    "response_style must be one of "
                    f"{_RESPONSE_STYLE_CHOICES}"
                ) from error
        if self.hit_count is not None:
            if not isinstance(self.hit_count, int) or isinstance(
                self.hit_count, bool
            ):
                raise ApplicationValidationError(
                    f"hit_count must be a non-negative integer, "
                    f"got {type(self.hit_count).__name__}"
                )
            if self.hit_count < 0:
                raise ApplicationValidationError(
                    f"hit_count must be a non-negative integer, "
                    f"got {self.hit_count}"
                )
        if self.query_rewritten is not None and not isinstance(
            self.query_rewritten, bool
        ):
            raise ApplicationValidationError(
                f"query_rewritten must be a bool, "
                f"got {type(self.query_rewritten).__name__}"
            )
        if self.citation_count is not None:
            if not isinstance(self.citation_count, int) or isinstance(
                self.citation_count, bool
            ):
                raise ApplicationValidationError(
                    "citation_count must be a non-negative integer, "
                    f"got {type(self.citation_count).__name__}"
                )
            if self.citation_count < 0:
                raise ApplicationValidationError(
                    "citation_count must be a non-negative integer, "
                    f"got {self.citation_count}"
                )
        tools = _require_sequence(self.tools, "tools")
        for index, item in enumerate(tools):
            if not isinstance(item, str):
                raise ApplicationValidationError(
                    f"tools[{index}] must be a non-empty string, "
                    f"got {type(item).__name__}"
                )
            if not item.strip():
                raise ApplicationValidationError(
                    f"tools[{index}] must be a non-empty string, got blank str"
                )
        object.__setattr__(self, "tools", tuple(tools))

    @classmethod
    def from_result(cls, result: AskResult) -> "RunMeta":
        """Project the observability fields of an ``AskResult``, dropping content."""
        return cls(
            model=result.model,
            latency_ms=result.latency_ms,
            usage=result.usage,
            settings=result.settings,
        )


@dataclass(frozen=True, slots=True)
class AskResponse:
    """Output of a prompt-selected ask/analyze use case.

    Attributes:
        answer (str): Model answer text.
        citations (Sequence[Citation]): Sources supporting the answer.
        tool_outputs (Sequence[InvokeToolResponse]): Optional tool results.
        run (RunMeta | None): Safe execution metadata for the turn. May be set
            without a model call (insufficient evidence). ``None`` only when the
            caller did not attach metadata.
        generation_hits (Sequence[ScoredChunk]): Hits that entered the
            generation prompt. Not serialized on HTTP.
    """

    answer: str
    citations: Sequence[Citation] = ()
    tool_outputs: Sequence["InvokeToolResponse"] = ()
    run: RunMeta | None = None
    generation_hits: Sequence[ScoredChunk] = ()

    def __post_init__(self) -> None:
        _require_text(self.answer, "answer")
        if self.run is not None and not isinstance(self.run, RunMeta):
            raise ApplicationValidationError(
                f"run must be a RunMeta, got {type(self.run).__name__}"
            )
        citations = _require_sequence(self.citations, "citations")
        for index, item in enumerate(citations):
            if not isinstance(item, Citation):
                raise ApplicationValidationError(
                    f"citations[{index}] must be a Citation, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "citations", tuple(citations))
        tool_outputs = _require_sequence(self.tool_outputs, "tool_outputs")
        for index, item in enumerate(tool_outputs):
            if not isinstance(item, InvokeToolResponse):
                raise ApplicationValidationError(
                    f"tool_outputs[{index}] must be an InvokeToolResponse, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "tool_outputs", tuple(tool_outputs))
        generation_hits = _require_sequence(self.generation_hits, "generation_hits")
        for index, item in enumerate(generation_hits):
            if not isinstance(item, ScoredChunk):
                raise ApplicationValidationError(
                    f"generation_hits[{index}] must be a ScoredChunk, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "generation_hits", tuple(generation_hits))


@dataclass(frozen=True, slots=True)
class IngestRequest:
    """Input for ingesting knowledge sources.

    Attributes:
        documents (Sequence[SourceDocument]): Knowledge documents to ingest.
    """

    documents: Sequence[SourceDocument] = ()

    def __post_init__(self) -> None:
        documents = _require_sequence(self.documents, "documents")
        for index, item in enumerate(documents):
            if not isinstance(item, SourceDocument):
                raise ApplicationValidationError(
                    f"documents[{index}] must be a SourceDocument, "
                    f"got {type(item).__name__}"
                )
        if not documents:
            raise ApplicationValidationError(
                "documents must contain at least one item"
            )
        object.__setattr__(self, "documents", tuple(documents))


@dataclass(frozen=True, slots=True)
class IngestResponse:
    """Outcome of an ingest request.

    Attributes:
        accepted_ids (Sequence[str]): Non-blank identifiers accepted for ingest.
        chunk_count (int): Total chunks stored for the request. Required with no
            default, so an unreported count cannot be mistaken for zero.
        chunks_embedded (int): Unique content hashes sent to the embedding model.
        chunks_reused (int): Remaining chunk slots served from the store or
            same-request fan-out. ``chunks_embedded + chunks_reused`` equals
            ``chunk_count``.
    """

    accepted_ids: Sequence[str]
    chunk_count: int
    chunks_embedded: int
    chunks_reused: int

    def __post_init__(self) -> None:
        accepted_ids = _require_sequence(self.accepted_ids, "accepted_ids")
        for index, item in enumerate(accepted_ids):
            _require_text(item, f"accepted_ids[{index}]")
        object.__setattr__(self, "accepted_ids", tuple(accepted_ids))
        _require_chunk_count(self.chunk_count)
        _require_chunk_count_field(self.chunks_embedded, "chunks_embedded")
        _require_chunk_count_field(self.chunks_reused, "chunks_reused")
        if self.chunks_embedded + self.chunks_reused != self.chunk_count:
            raise ApplicationValidationError(
                "chunks_embedded + chunks_reused must equal chunk_count, got "
                f"{self.chunks_embedded} + {self.chunks_reused} != {self.chunk_count}"
            )


@dataclass(frozen=True, slots=True)
class InvokeToolRequest:
    """Input for invoking a named tool.

    Attributes:
        tool_name (str): Tool identifier matching a registered tool port.
        arguments (Mapping[str, object]): JSON-compatible tool arguments (copied
            into a plain ``dict``).
    """

    tool_name: str
    arguments: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.tool_name, "tool_name")
        if not isinstance(self.arguments, Mapping):
            raise ApplicationValidationError(
                f"arguments must be a mapping, "
                f"got {type(self.arguments).__name__}"
            )
        for key in self.arguments:
            if not isinstance(key, str):
                raise ApplicationValidationError(
                    f"arguments keys must be non-blank strings, "
                    f"got {type(key).__name__}"
                )
            if not key.strip():
                raise ApplicationValidationError(
                    "arguments keys must be non-blank strings, got blank str"
                )
        object.__setattr__(self, "arguments", dict(self.arguments))


@dataclass(frozen=True, slots=True)
class InvokeToolResponse:
    """Outcome of a tool invocation.

    Attributes:
        tool_name (str): Tool that produced the result.
        result (str): Tool output text, matching ``Tool.run``.
    """

    tool_name: str
    result: str

    def __post_init__(self) -> None:
        _require_text(self.tool_name, "tool_name")
        _require_text(self.result, "result")


@dataclass(frozen=True, slots=True)
class RetrieveRequest:
    """Input for metadata-filtered semantic retrieval.

    Attributes:
        query (str): Natural-language query to embed and search with. May be
            blank when ``identifiers`` is non-empty (identifier-only lookup).
        retrieval_limit (int): Positive cap on ranked hits (filter-then-limit).
        metadata_filters (Mapping[str, str] | None): Optional opaque exact-match
            AND filters over ``SourceMetadata.extra``. ``None`` or ``{}`` means
            unfiltered top-k. Copied into a plain ``dict`` when present.
        project_id (str | None): Optional confirmed-association project scope.
        contexts (tuple[str, ...]): Optional context tokens; filter before limit.
        identifiers (tuple[str, ...]): Exact external keys looked up independently
            and merged ahead of hybrid hits.
    """

    query: str = ""
    retrieval_limit: int = 8
    metadata_filters: Mapping[str, str] | None = None
    project_id: str | None = None
    contexts: tuple[str, ...] = ()
    identifiers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.query, str):
            raise ApplicationValidationError(
                f"query must be a string, got {type(self.query).__name__}"
            )
        object.__setattr__(self, "query", self.query.strip())
        object.__setattr__(
            self,
            "retrieval_limit",
            _require_positive_retrieval_limit(self.retrieval_limit),
        )
        object.__setattr__(
            self,
            "metadata_filters",
            _require_metadata_filters(self.metadata_filters),
        )
        if self.project_id is not None:
            _require_text(self.project_id, "project_id")
        if not isinstance(self.contexts, tuple) or not all(
            isinstance(item, str) and item.strip() for item in self.contexts
        ):
            raise ApplicationValidationError(
                "contexts must be a tuple of non-empty strings"
            )
        if not isinstance(self.identifiers, tuple) or not all(
            isinstance(item, str) and item.strip() for item in self.identifiers
        ):
            raise ApplicationValidationError(
                "identifiers must be a tuple of non-empty strings"
            )
        if not self.query and not self.identifiers:
            raise ApplicationValidationError(
                "query or identifiers must be provided"
            )


@dataclass(frozen=True, slots=True)
class RetrieveResponse:
    """Outcome of a retrieve request.

    Attributes:
        hits (Sequence[ScoredChunk]): Ranked chunks with full provenance.
    """

    hits: Sequence[ScoredChunk] = ()

    def __post_init__(self) -> None:
        hits = _require_sequence(self.hits, "hits")
        for index, item in enumerate(hits):
            if not isinstance(item, ScoredChunk):
                raise ApplicationValidationError(
                    f"hits[{index}] must be a ScoredChunk, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "hits", tuple(hits))


@dataclass(frozen=True, slots=True)
class RewriteRetrieveResponse:
    """Outcome of rewrite-then-retrieve.

    Attributes:
        hits (Sequence[ScoredChunk]): Ranked chunks with full provenance.
        original_query (str): The caller's natural-language query before rewrite.
        rewritten_query (str): The retrieval-oriented query that was embedded.
    """

    original_query: str
    rewritten_query: str
    hits: Sequence[ScoredChunk] = ()

    def __post_init__(self) -> None:
        # Both blank is allowed for identifier-only retrieve (#673); a single
        # blank field is not.
        if not isinstance(self.original_query, str):
            raise ApplicationValidationError(
                "original_query must be a string, "
                f"got {type(self.original_query).__name__}"
            )
        if not isinstance(self.rewritten_query, str):
            raise ApplicationValidationError(
                "rewritten_query must be a string, "
                f"got {type(self.rewritten_query).__name__}"
            )
        original_blank = not self.original_query.strip()
        rewritten_blank = not self.rewritten_query.strip()
        if original_blank and not rewritten_blank:
            raise ApplicationValidationError("original_query must be non-empty")
        if rewritten_blank and not original_blank:
            raise ApplicationValidationError("rewritten_query must be non-empty")
        hits = _require_sequence(self.hits, "hits")
        for index, item in enumerate(hits):
            if not isinstance(item, ScoredChunk):
                raise ApplicationValidationError(
                    f"hits[{index}] must be a ScoredChunk, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "hits", tuple(hits))

    @property
    def was_rewritten(self) -> bool:
        """Whether rewrite changed the query beyond leading/trailing whitespace."""
        return self.original_query.strip() != self.rewritten_query.strip()


class ConnectorSyncStatus(StrEnum):
    """Per-document result of one connector synchronization run."""

    INGESTED = "ingested"
    UPDATED = "updated"
    METADATA_UPDATED = "metadata_updated"
    SKIPPED = "skipped"
    FAILED = "failed"
    REMOVED = "removed"
    RESTORED = "restored"


@dataclass(frozen=True, slots=True)
class ConnectorSyncOutcome:
    """Outcome for one listed connector document.

    ``error_type`` is an exception class name only; it must never carry
    exception messages or provider payload text.

    Args:
        source_id (str): Logical connector identity of the document.
        status (ConnectorSyncStatus): Ingested, updated, metadata-updated,
            skipped, failed, removed, or restored.
        chunk_count (int): Chunks stored for ingested/updated/metadata-updated/
            skipped/restored rows;
            ``0`` when failed or removed.
        chunks_embedded (int): Unique hashes embedded for ingest/update; ``0``
            for skipped, metadata-updated, failed, and removed. Restored keeps
            the underlying outcome's counts.
        chunks_reused (int): Chunk slots reused for ingest/update; ``0`` for
            skipped, metadata-updated, failed, and removed.
        error_type (str | None): Exception class name when ``status`` is failed.
        previous_locator (str | None): Prior locator when identity resolution
            detected a rename or move.
    """

    source_id: str
    status: ConnectorSyncStatus
    chunk_count: int
    chunks_embedded: int
    chunks_reused: int
    error_type: str | None = None
    previous_locator: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.source_id, "source_id")
        if not isinstance(self.status, ConnectorSyncStatus):
            raise ApplicationValidationError(
                f"status must be a ConnectorSyncStatus, "
                f"got {type(self.status).__name__}"
            )
        _require_chunk_count(self.chunk_count)
        _require_chunk_count_field(self.chunks_embedded, "chunks_embedded")
        _require_chunk_count_field(self.chunks_reused, "chunks_reused")
        if self.error_type is not None:
            _require_text(self.error_type, "error_type")
        if self.previous_locator is not None:
            _require_text(self.previous_locator, "previous_locator")


@dataclass(frozen=True, slots=True)
class ConnectorSyncResponse:
    """Ordered per-document outcomes of a connector sync run.

    Listing outcomes come first (in listing order). Removals, when present,
    are appended after the listing outcomes and sorted by ``source_id``.

    Args:
        outcomes (Sequence[ConnectorSyncOutcome]): Listing results, then
            optional removals sorted by ``source_id``.
    """

    outcomes: Sequence[ConnectorSyncOutcome]

    def __post_init__(self) -> None:
        outcomes = _require_sequence(self.outcomes, "outcomes")
        for index, item in enumerate(outcomes):
            if not isinstance(item, ConnectorSyncOutcome):
                raise ApplicationValidationError(
                    f"outcomes[{index}] must be a ConnectorSyncOutcome, "
                    f"got {type(item).__name__}"
                )
        object.__setattr__(self, "outcomes", tuple(outcomes))

    @property
    def ingested_count(self) -> int:
        """Number of documents first-time ingested (or recovered) in this run."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.INGESTED
        )

    @property
    def updated_count(self) -> int:
        """Number of documents re-ingested over a previously READY row."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.UPDATED
        )

    @property
    def metadata_updated_count(self) -> int:
        """Number of documents whose metadata changed without re-embedding."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.METADATA_UPDATED
        )

    @property
    def skipped_count(self) -> int:
        """Number of documents skipped because the revision was unchanged."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.SKIPPED
        )

    @property
    def failed_count(self) -> int:
        """Number of documents that failed without aborting the run."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.FAILED
        )

    @property
    def removed_count(self) -> int:
        """Number of catalog rows hard-deleted by reconcile in this run."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.REMOVED
        )

    @property
    def restored_count(self) -> int:
        """Number of previously removed identities restored in this run."""
        return sum(
            1
            for outcome in self.outcomes
            if outcome.status is ConnectorSyncStatus.RESTORED
        )

    @property
    def chunks_embedded(self) -> int:
        """Sum of per-outcome ``chunks_embedded`` counts."""
        return sum(outcome.chunks_embedded for outcome in self.outcomes)

    @property
    def chunks_reused(self) -> int:
        """Sum of per-outcome ``chunks_reused`` counts."""
        return sum(outcome.chunks_reused for outcome in self.outcomes)
