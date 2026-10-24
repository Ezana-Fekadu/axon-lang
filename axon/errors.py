"""Typed failures shared by the tool registry and the interpreter."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class FailureKind(Enum):
    NotFound = "NotFound"
    Timeout = "Timeout"
    RateLimit = "RateLimit"
    AuthError = "AuthError"
    BadOutput = "BadOutput"
    Ambiguous = "Ambiguous"


# Default `recoverable` hint per kind (see spec/failures.md).
_RECOVERABLE = {
    FailureKind.Timeout: True,
    FailureKind.RateLimit: True,
    FailureKind.BadOutput: False,
    FailureKind.NotFound: False,
    FailureKind.AuthError: False,
    FailureKind.Ambiguous: False,
}


@dataclass
class Failure:
    kind: FailureKind
    reason: str
    step: str
    recoverable: bool
    context: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def of(cls, kind: FailureKind, reason: str, step: str,
           recoverable: bool | None = None, **context: Any) -> "Failure":
        if recoverable is None:
            recoverable = _RECOVERABLE[kind]
        return cls(kind, reason, step, recoverable, dict(context))

    def __str__(self) -> str:
        return f"[{self.kind.value}] {self.reason} (step={self.step}, recoverable={self.recoverable})"


class AxonFailure(Exception):
    """Raised anywhere a typed Failure occurs."""

    def __init__(self, failure: Failure):
        self.failure = failure
        super().__init__(str(failure))
