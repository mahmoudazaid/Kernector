"""Domain errors."""


class DomainValidationError(ValueError):
    """A domain invariant was violated."""


class ConfigurationBoundaryError(RuntimeError):
    """Missing or invalid environment configuration at a composition boundary.

    Marker base so infrastructure adapters can let typed config failures pass
    through without importing ``application.errors``. Application
    ``ConfigurationError`` (and subclasses) inherit this type.

    Do not raise this marker directly from adapters — raise a concrete
    application ``ConfigurationError`` subclass (or let composition map an
    infrastructure config error onto one) so presentation can classify it.
    """


class UnknownProviderError(DomainValidationError):
    """The provider id is not in the capability registry."""


class UnsupportedProviderPurposeError(DomainValidationError):
    """The provider is known but does not advertise the requested purpose."""


class ProviderError(RuntimeError):
    """An LLM, embedding, or query-rewrite provider call failed at runtime.

    Exception text is diagnostic only and must never include vendor bodies,
    headers, or secret fragments. Do not retain an unsafe vendor exception as
    ``__cause__``. Presentation must always map ``ProviderError`` to a fixed
    user-safe message; it must not render ``str(error)``.
    """


class ProviderAuthError(ProviderError):
    """Provider credentials or permissions were rejected."""


class ProviderCreditsError(ProviderError):
    """The provider rejected the call because credits or quota are exhausted."""


class ProviderModelUnavailableError(ProviderError):
    """The requested model is missing or unavailable on the provider."""


class ProviderRateLimitError(ProviderError):
    """The provider throttled the request."""


class ProviderTimeoutError(ProviderError):
    """The provider call timed out before a usable response arrived."""


class ProviderNetworkError(ProviderError):
    """The provider could not be reached over the network."""


class QueryRewriterError(ProviderError):
    """The query rewriter failed to produce a usable retrieval query.

    Provider-neutral: adapters raise this from ``rewrite()`` when the model
    returns blank or non-string content after normalization. Invocation
    failures that match a known provider category raise that
    ``ProviderError`` subclass instead so presentation can distinguish them.
    Application code still catches ``QueryRewriterError`` for unusable
    rewrite content.
    """


class VectorStoreError(RuntimeError):
    """A vector-store adapter failed on a read or write operation.

    Empty search results are not this error — they are a normal empty sequence.
    """


class ToolArgumentValidationError(DomainValidationError):
    """Tool arguments were rejected before execution began.

    Callers should treat this as validation, not as an operational tool failure.
    """


class TrustedToolValidationError(ToolArgumentValidationError):
    """Tool argument rejection whose ``safe_message`` may reach MCP callers.

    Subclasses must build ``safe_message`` only from fixed text and bounded,
    sanitized identifiers (never raw input content). Other
    ``ToolArgumentValidationError`` types stay behind the generic MCP message.
    """

    def __init__(self, safe_message: str) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message


class ToolFailureError(RuntimeError):
    """A tool port invocation failed after valid arguments were accepted.

    ``Tool.run`` documents this type so callers have one known operational
    failure to catch, distinct from ``ToolArgumentValidationError``.
    """


class ToolTargetNotFoundError(ToolFailureError):
    """The resource a tool targets does not exist in the caller's scope.

    Unknown ids and ids owned by another workspace are indistinguishable.
    """


class ToolVersionConflictError(ToolFailureError):
    """A compare-and-swap version supplied to a tool no longer matches."""


class ToolEvidenceChangedError(ToolFailureError):
    """Live source evidence changed since the tool's target was confirmed."""


class ToolSourceNotConnectedError(ToolFailureError):
    """The live source a tool needs has no usable authorization grant."""


class ToolUnsupportedSourceError(ToolFailureError):
    """No live source the tool can read accepts the requested locator."""


class ToolSourceProviderMismatchError(ToolFailureError):
    """The requested provider rejects a locator another live source accepts."""


class ToolInsufficientEvidenceError(ToolFailureError):
    """The live source returned no usable grounded evidence for the tool."""


class ToolUnavailableError(ToolFailureError):
    """The capability behind a tool is disabled for this deployment."""


class ToolVectorStoreOutOfSyncError(ToolFailureError):
    """Catalog READY status does not match workspace vectors for a source."""


class ToolUnsupportedCapabilityError(ToolFailureError):
    """The connected provider cannot describe the requested configuration."""


class ToolMissingConfigurationError(ToolFailureError):
    """The workspace has no usable provider connection or selection."""


class ToolMissingChatModelError(ToolFailureError):
    """The workspace has no active AI model profile for chat."""


class ToolPermissionDeniedError(ToolFailureError):
    """The caller, project, or provider credentials are not authorized."""


class ToolRateLimitedError(ToolFailureError):
    """The connected provider throttled the request."""


class ToolConnectionFailedError(ToolFailureError):
    """The connected provider could not be reached."""


class ToolTemporarilyUnavailableError(ToolFailureError):
    """Provider metadata was incomplete, malformed, or temporarily unavailable."""


class ToolMetadataInsufficientError(ToolFailureError):
    """Create metadata cannot support the requested validation or write."""


class ToolApprovalRequiredError(ToolFailureError):
    """A mutating tool requires approval before execution."""


class ToolApprovalInvalidatedError(ToolFailureError):
    """A prior approval no longer matches the payload or metadata."""


class ToolAmbiguousWriteError(ToolFailureError):
    """A write outcome is ambiguous; surfaces must not advise retry."""


class ToolDuplicateSuspectedError(ToolFailureError):
    """A write may have duplicated an existing resource."""


class ConnectorError(RuntimeError):
    """A connector adapter failed without exposing provider details."""


class ConnectorAuthError(ConnectorError):
    """Credentials or permissions were rejected."""


class ConnectorNotFoundError(ConnectorError):
    """The requested remote resource does not exist."""


class ConnectorUnavailableError(ConnectorError):
    """The provider is temporarily unreachable or throttling requests."""


class ConnectorRateLimitError(ConnectorUnavailableError):
    """The provider rejected the call due to rate limiting."""


class ConnectorTimeoutError(ConnectorUnavailableError):
    """The provider request timed out."""


class ConnectorNetworkError(ConnectorUnavailableError):
    """A transport-level failure prevented reaching the provider."""


class ConnectorProtocolError(ConnectorError):
    """The provider returned a redirect or non-API response body."""


class ToolApprovalNotFoundError(DomainValidationError):
    """No pending approval matches the trusted conversation and approval id."""


class ToolApprovalConflictError(DomainValidationError):
    """A conflicting decision was submitted for an already-resolved approval."""
