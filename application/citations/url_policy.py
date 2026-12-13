"""CitationUrlPolicy port and trusted-origin types (ADR 0020 D4 / #697).

Composition provides the sole concrete evaluator. Application stays free of
connector hosts and URL-parsing frameworks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

CitationUrlRejectReason = Literal[
    "invalid_uri",
    "disallowed_scheme",
    "untrusted_origin",
    "secret_bearing",
    "unsafe_relative",
]


@dataclass(frozen=True, slots=True)
class TrustedOrigin:
    """Canonical origin tuple for citation URL matching.

    ``port`` is ``None`` when the URL uses the scheme default (80/443).
    ``hostname`` is lowercase ASCII / punycode.
    """

    scheme: str
    hostname: str
    port: int | None = None


@dataclass(frozen=True, slots=True)
class TrustedOriginSet:
    """Workspace-scoped set of trusted citation origins."""

    origins: frozenset[TrustedOrigin]

    def __contains__(self, item: object) -> bool:
        return isinstance(item, TrustedOrigin) and item in self.origins

    def __bool__(self) -> bool:
        return bool(self.origins)

    def __len__(self) -> int:
        return len(self.origins)


@dataclass(frozen=True, slots=True)
class CitationUrlDecision:
    """Result of evaluating one candidate citation URI.

    Reject reasons must never echo the rejected URI or secret substrings.
    """

    allowed: bool
    reason: CitationUrlRejectReason | None = None

    def __post_init__(self) -> None:
        if self.allowed and self.reason is not None:
            raise ValueError("allowed decisions must not carry a reject reason")
        if not self.allowed and self.reason is None:
            raise ValueError("rejected decisions require a closed reason")


@runtime_checkable
class CitationUrlPolicy(Protocol):
    """Shared port: every citation / preview / external URL goes through here."""

    def evaluate(
        self, uri: str, *, trusted_origins: TrustedOriginSet
    ) -> CitationUrlDecision:
        """Return whether *uri* may be disclosed under *trusted_origins*."""
        ...
