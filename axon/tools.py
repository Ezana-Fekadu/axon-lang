"""
Tool registry. A handler is `async def handler(op: str, args: dict) -> Any`
and may raise AxonFailure. Positional args arrive keyed "0", "1", ...
The built-in handlers are deterministic STUBS for development and tests;
register real implementations with `registry.register(name, handler)`.
"""
from __future__ import annotations
import asyncio
from typing import Any, Awaitable, Callable

from .errors import AxonFailure, Failure, FailureKind

Handler = Callable[[str, dict[str, Any]], Awaitable[Any]]


class ToolRegistry:
    def __init__(self, stubs: bool = True):
        self._handlers: dict[str, Handler] = {}
        if stubs:
            for name, h in (("llm", _llm), ("web", _web), ("scholar", _scholar),
                            ("code", _code), ("db", _db), ("memory", _memory)):
                self.register(name, h)

    def register(self, name: str, handler: Handler) -> None:
        self._handlers[name] = handler

    def has(self, name: str) -> bool:
        return name in self._handlers

    async def call(self, tool: str, op: str, args: dict[str, Any]) -> Any:
        step = f"@{tool}.{op}"
        handler = self._handlers.get(tool)
        if handler is None:
            raise AxonFailure(Failure.of(FailureKind.NotFound, f"no tool registered for @{tool}", step))
        try:
            return await handler(op, args)
        except AxonFailure as e:
            if not e.failure.step:
                e.failure.step = step
            raise
        except Exception as e:  # handler bug or unexpected tool error
            raise AxonFailure(Failure.of(FailureKind.BadOutput, f"{type(e).__name__}: {e}", step))


def _no_op(tool: str, op: str) -> AxonFailure:
    return AxonFailure(Failure.of(FailureKind.NotFound, f"@{tool} has no op '{op}'", f"@{tool}.{op}"))


def _arg(args: dict, pos: str, name: str, default: Any = None) -> Any:
    return args.get(pos, args.get(name, default))


# ---- deterministic stubs ---------------------------------------------------
_FILLER = ("This is a deterministic stub summary produced for local testing. "
           "It stands in for real model output and exists only so programs "
           "can be executed end to end without network access or API keys.")


async def _llm(op, args):
    await asyncio.sleep(0)
    if op == "summarize":
        item = _arg(args, "0", "doc", "")
        title = item.get("title") if isinstance(item, dict) else str(item)[:40]
        return f"Summary of {title}. {_FILLER}"
    if op == "compose":
        return "\n\n".join(str(v) for v in args.values())
    if op == "answer":
        return f"[stub answer] {_arg(args, '0', 'q', '')}"
    if op == "score_relevance":
        item = _arg(args, "0", "item", "")
        text = item.get("title", "") if isinstance(item, dict) else str(item)
        score = (sum(map(ord, text)) % 100) / 100
        return {**item, "relevance": score} if isinstance(item, dict) else {"item": item, "relevance": score}
    raise _no_op("llm", op)


async def _web(op, args):
    await asyncio.sleep(0)
    if op == "search":
        q = _arg(args, "0", "q", "")
        return [{"title": f"Result {i} for {q}", "url": f"https://example.com/{i}"} for i in range(5)]
    if op == "fetch":
        return f"[stub content from {_arg(args, '0', 'url', '')}]"
    raise _no_op("web", op)


async def _scholar(op, args):
    await asyncio.sleep(0)
    if op == "search":
        q, top = _arg(args, "0", "q", ""), int(args.get("top", 5))
        return [{"title": f"Paper {i}: {q}", "citations": 100 * (i % 7) + i, "abstract": f"Abstract {i}"}
                for i in range(top)]
    raise _no_op("scholar", op)


async def _code(op, args):
    await asyncio.sleep(0)
    if op == "run":
        return {"stdout": f"[stub ran {_arg(args, '0', 'script', '')}]", "exit_code": 0}
    raise _no_op("code", op)


async def _db(op, args):
    await asyncio.sleep(0)
    if op == "get":
        return {"collection": _arg(args, "0", "collection"), "name": "stub record"}
    if op == "find":
        return [{"id": 1, "name": "stub result"}]
    raise _no_op("db", op)


async def _memory(op, args):
    if op == "recall":
        return None  # nothing remembered
    if op == "store":
        return True
    raise _no_op("memory", op)
