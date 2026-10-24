"""
AXON Tool Registry
------------------
Defines the tool call interface and provides a stub registry
for testing. Production implementations register real tools here.
"""

from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Awaitable


class FailureKind(Enum):
    NotFound  = "NotFound"
    Timeout   = "Timeout"
    RateLimit = "RateLimit"
    AuthError = "AuthError"
    BadOutput = "BadOutput"
    Ambiguous = "Ambiguous"


@dataclass
class Failure:
    kind: FailureKind
    reason: str
    step: str
    recoverable: bool
    context: dict[str, Any] = field(default_factory=dict)

    def __str__(self):
        return f"[{self.kind.value}] {self.reason} (step={self.step}, recoverable={self.recoverable})"


# A tool handler is an async function: (op, args) -> Any | raises Failure
ToolHandler = Callable[[str, dict[str, Any]], Awaitable[Any]]


class ToolRegistry:
    """
    Registry that maps @tool_name -> handler.

    Register tools with:
        registry.register("web", my_web_handler)

    Handlers receive (op: str, args: dict) and return a value or raise
    a Failure wrapped in AxonToolError.
    """

    def __init__(self):
        self._handlers: dict[str, ToolHandler] = {}
        self._register_stubs()

    def register(self, name: str, handler: ToolHandler):
        self._handlers[name] = handler

    async def call(self, tool: str, op: str, args: dict[str, Any]) -> Any:
        handler = self._handlers.get(tool)
        if handler is None:
            raise AxonToolError(Failure(
                kind=FailureKind.NotFound,
                reason=f"No tool registered for @{tool}",
                step=f"@{tool}.{op}",
                recoverable=False,
            ))
        try:
            return await handler(op, args)
        except AxonToolError:
            raise
        except Exception as e:
            raise AxonToolError(Failure(
                kind=FailureKind.BadOutput,
                reason=str(e),
                step=f"@{tool}.{op}",
                recoverable=False,
            ))

    # ------------------------------------------------------------------
    # Stub handlers for development / testing
    # ------------------------------------------------------------------

    def _register_stubs(self):
        self.register("llm",     self._stub_llm)
        self.register("web",     self._stub_web)
        self.register("scholar", self._stub_scholar)
        self.register("code",    self._stub_code)
        self.register("db",      self._stub_db)
        self.register("memory",  self._stub_memory)

    async def _stub_llm(self, op: str, args: dict) -> Any:
        await asyncio.sleep(0.01)  # simulate latency
        if op == "summarize":
            doc = args.get("0") or args.get("doc", "")
            return f"[stub summary of: {str(doc)[:60]}...]"
        if op == "compose":
            parts = [str(v) for v in args.values()]
            return "\n\n".join(parts)
        if op == "answer":
            return f"[stub answer to: {args.get('0', '')}]"
        raise AxonToolError(Failure(
            kind=FailureKind.NotFound,
            reason=f"@llm has no op '{op}'",
            step=f"@llm.{op}",
            recoverable=False,
        ))

    async def _stub_web(self, op: str, args: dict) -> Any:
        await asyncio.sleep(0.01)
        if op == "search":
            q = args.get("0") or args.get("q", "")
            return [{"title": f"Result {i} for {q}", "url": f"https://example.com/{i}"} for i in range(5)]
        if op == "fetch":
            url = args.get("0") or args.get("url", "")
            return f"[stub content from {url}]"
        raise AxonToolError(Failure(
            kind=FailureKind.NotFound,
            reason=f"@web has no op '{op}'",
            step=f"@web.{op}",
            recoverable=False,
        ))

    async def _stub_scholar(self, op: str, args: dict) -> Any:
        await asyncio.sleep(0.01)
        if op == "search":
            q = args.get("0") or args.get("q", "")
            top = int(args.get("top", 5))
            return [
                {"title": f"Paper {i}: {q}", "citations": 1000 - i * 100, "abstract": f"Abstract {i}"}
                for i in range(top)
            ]
        raise AxonToolError(Failure(
            kind=FailureKind.NotFound,
            reason=f"@scholar has no op '{op}'",
            step=f"@scholar.{op}",
            recoverable=False,
        ))

    async def _stub_code(self, op: str, args: dict) -> Any:
        await asyncio.sleep(0.01)
        if op == "run":
            script = args.get("0") or args.get("script", "")
            return {"stdout": f"[stub output of: {str(script)[:40]}]", "exit_code": 0}
        raise AxonToolError(Failure(
            kind=FailureKind.NotFound,
            reason=f"@code has no op '{op}'",
            step=f"@code.{op}",
            recoverable=False,
        ))

    async def _stub_db(self, op: str, args: dict) -> Any:
        await asyncio.sleep(0.01)
        if op == "get":
            return {"id": args.get("id"), "name": "Stub Record"}
        if op == "find":
            return [{"id": 1, "name": "Stub Result"}]
        raise AxonToolError(Failure(
            kind=FailureKind.NotFound,
            reason=f"@db has no op '{op}'",
            step=f"@db.{op}",
            recoverable=False,
        ))

    async def _stub_memory(self, op: str, args: dict) -> Any:
        if op == "recall":
            return None  # nil — not found in memory store
        if op == "store":
            return True
        raise AxonToolError(Failure(
            kind=FailureKind.NotFound,
            reason=f"@memory has no op '{op}'",
            step=f"@memory.{op}",
            recoverable=False,
        ))


class AxonToolError(Exception):
    """Raised by tool handlers to signal a typed Failure."""
    def __init__(self, failure: Failure):
        self.failure = failure
        super().__init__(str(failure))
