"""
AXON tree-walking interpreter (async).

Semantics implemented here (kept in sync with spec/):
  * bindings are immutable unless declared `mut`; `rank`, `await`, retry and
    `fallback` deliberately rebind an existing name.
  * truthiness: nil, false, 0, "" and empty collections are falsy.
  * `guard` only inspects a condition. Tool failures propagate to the caller
    unless the statement sits in a `par tolerant` block (-> nil).
  * `guard ... else retry` re-runs the most recent fetch/bind/recall in the
    same block, then re-checks the condition.
  * `guard x != nil else fallback(v)` assigns v to x (left-hand variable).
  * each statement directly inside `par` is one concurrent branch.
  * `delegate` is non-blocking and yields a handle; `await` resolves it.
"""
from __future__ import annotations
import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .ast_nodes import *
from .errors import AxonFailure, Failure, FailureKind
from .tools import ToolRegistry

_BUILTIN_ATTRS = {
    "len": lambda v: len(v) if isinstance(v, (str, list, dict)) else None,
    "word_count": lambda v: len(v.split()) if isinstance(v, str) else None,
}


def truthy(v: Any) -> bool:
    return bool(v)


@dataclass
class RunResult:
    result: Any
    effects: list[dict]
    trace: list[dict]
    warnings: list[str]


class Handle:
    """A pending delegated task."""
    def __init__(self, fut: "asyncio.Task", label: str):
        self.fut, self.label = fut, label

    def __repr__(self):
        return f"<Handle {self.label}>"


class Frame:
    def __init__(self, task: str):
        self.task = task
        self.scope: dict[str, Any] = {}
        self.mutable: set[str] = set()
        self.result: Any = None
        self.has_result = False

    def bind(self, name: str, value: Any, mutable: bool = False, force: bool = False, line: int = 0):
        if name in self.scope and name not in self.mutable and not force:
            raise AxonFailure(Failure.of(
                FailureKind.BadOutput,
                f"cannot rebind immutable '{name}' (declare with `mut` to allow)",
                f"{self.task}:{line}"))
        self.scope[name] = value
        if mutable:
            self.mutable.add(name)


class Interpreter:
    def __init__(self, registry: ToolRegistry | None = None, *,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 trace: bool = True):
        self.registry = registry or ToolRegistry()
        self._sleep = sleep
        self._trace_on = trace
        self.tasks: dict[str, TaskNode] = {}
        self.memo_cache: dict[str, Any] = {}
        self.events: list[dict] = []
        self.effects: list[dict] = []
        self._pending: list[Handle] = []
        self._t0 = time.monotonic()

    # ------------------------------------------------------------------ API
    async def run(self, program: Program, entry: str | None = None,
                  inputs: dict[str, Any] | None = None) -> RunResult:
        self.tasks = {t.name: t for t in program.tasks}
        name = entry or program.tasks[0].name
        if name not in self.tasks:
            raise AxonFailure(Failure.of(FailureKind.NotFound, f"no task named {name}", "run"))
        try:
            result = await self.run_task(self.tasks[name], inputs or {})
        finally:
            warnings = await self._drain_pending()
        return RunResult(result, self.effects, self.events, warnings)

    def _trace(self, task: str, kind: str, **data):
        if self._trace_on:
            self.events.append({"t": round(time.monotonic() - self._t0, 4),
                                "task": task, "event": kind, **data})

    async def _drain_pending(self) -> list[str]:
        """Delegates nobody awaited must still finish; surface their failures."""
        warnings = []
        for h in self._pending:
            try:
                await h.fut
            except AxonFailure as e:
                warnings.append(f"unobserved failure in {h.label}: {e.failure}")
            except asyncio.CancelledError:
                pass
        self._pending.clear()
        return warnings

    # ----------------------------------------------------------------- tasks
    async def run_task(self, task: TaskNode, inputs: dict[str, Any]) -> Any:
        f = Frame(task.name)
        self._trace(task.name, "task_start", goal=task.goal)
        for path, expr in task.ctx.items():  # ctx supplies defaults
            self._set_path(f, path, await self._eval(expr, f))
        for k, v in inputs.items():          # inputs override
            f.scope[k] = v
            f.mutable.discard(k)
        await self._block(task.stmts, f)
        self._trace(task.name, "task_end")
        return f.result

    @staticmethod
    def _set_path(f: Frame, path: str, value: Any):
        parts = path.split(".")
        if len(parts) == 1:
            f.scope[parts[0]] = value
            return
        node = f.scope.setdefault(parts[0], {})
        for p in parts[1:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = value

    # ------------------------------------------------------------ statements
    async def _block(self, stmts: list[Stmt], f: Frame):
        producer: Stmt | None = None
        for s in stmts:
            if isinstance(s, GuardStmt):
                await self._guard(s, f, producer)
                continue
            await self._exec(s, f)
            if isinstance(s, (FetchStmt, BindStmt, RecallStmt)):
                producer = s

    async def _exec(self, s: Stmt, f: Frame, force: bool = False):
        if isinstance(s, FetchStmt):
            value = await self._fetch(s, f)
            f.bind(s.binding, value, force=force, line=s.line)
            self._trace(f.task, "fetch", binding=s.binding, line=s.line)
        elif isinstance(s, BindStmt):
            f.bind(s.binding, await self._eval(s.expr, f), s.mutable, force, s.line)
        elif isinstance(s, RecallStmt):
            v = await self.registry.call("memory", "recall", {"0": s.query})
            f.bind(s.binding, v, force=force, line=s.line)
            self._trace(f.task, "recall", binding=s.binding, hit=v is not None)
        elif isinstance(s, RankStmt):
            self._rank(s, f)
        elif isinstance(s, ParStmt):
            await self._par(s, f)
        elif isinstance(s, EmitStmt):
            v = await self._eval(s.expr, f)
            if s.channel == "result":
                f.result, f.has_result = v, True
            elif s.channel == "side_effect":
                self.effects.append({"task": f.task, "value": v})
            else:
                raise self._fail(FailureKind.BadOutput,
                                 f"emit channel must be 'result' or 'side_effect', got '{s.channel}'", f, s.line)
            self._trace(f.task, "emit", channel=s.channel)
        elif isinstance(s, DelegateStmt):
            await self._delegate(s, f, force)
        elif isinstance(s, AwaitStmt):
            await self._await(s, f)
        elif isinstance(s, RaiseStmt):
            raise self._fail(self._kind(s.kind, f, s.line), s.reason, f, s.line)
        else:
            raise TypeError(f"unknown statement {type(s).__name__}")

    def _fail(self, kind: FailureKind, reason: str, f: Frame, line: int, **ctx) -> AxonFailure:
        return AxonFailure(Failure.of(kind, reason, f"{f.task}:{line}", **ctx))

    def _kind(self, name: str, f: Frame, line: int) -> FailureKind:
        try:
            return FailureKind[name]
        except KeyError:
            raise self._fail(FailureKind.BadOutput, f"unknown failure kind '{name}'", f, line)

    async def _fetch(self, s: FetchStmt, f: Frame) -> Any:
        args = {k: await self._eval(v, f) for k, v in s.call.args.items()}
        key = None
        if s.memoize:
            key = json.dumps([s.call.tool, s.call.op, args], sort_keys=True, default=repr)
            if key in self.memo_cache:
                self._trace(f.task, "memo_hit", binding=s.binding)
                return self.memo_cache[key]
        value = await self.registry.call(s.call.tool, s.call.op, args)
        if key is not None:
            self.memo_cache[key] = value
        return value

    def _rank(self, s: RankStmt, f: Frame):
        items = self._lookup(s.binding, f, s.line)
        if not isinstance(items, list):
            raise self._fail(FailureKind.BadOutput, f"rank needs a list, '{s.binding}' is {type(items).__name__}", f, s.line)

        def score(x):
            v = x.get(s.key) if isinstance(x, dict) else getattr(x, s.key, None)
            return v if isinstance(v, (int, float)) else 0

        out = sorted(items, key=score, reverse=True)
        f.bind(s.binding, out[: s.take] if s.take is not None else out, force=True)

    async def _par(self, s: ParStmt, f: Frame):
        async def branch(stmt):
            try:
                await self._block([stmt], f)
            except AxonFailure as e:
                if not s.tolerant:
                    raise
                for name in self._produced(stmt):
                    f.bind(name, None, force=True)
                self._trace(f.task, "par_branch_failed", failure=str(e.failure))

        tasks = [asyncio.ensure_future(branch(st)) for st in s.stmts]
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        for p in pending:
            p.cancel()
        for d in done:
            if d.exception():
                raise d.exception()

    @staticmethod
    def _produced(stmt) -> list[str]:
        b = getattr(stmt, "binding", None)
        return [b] if b else []

    async def _delegate(self, s: DelegateStmt, f: Frame, force: bool):
        args = {k: await self._eval(v, f) for k, v in s.args.items()}
        label = f"{s.agent}:{s.task}"
        if s.task in self.tasks:
            coro = self.run_task(self.tasks[s.task], args)
        elif self.registry.has(s.agent):
            coro = self.registry.call(s.agent, s.task, args)
        else:
            raise self._fail(FailureKind.NotFound, f"no task '{s.task}' and no agent @{s.agent}", f, s.line)
        handle = Handle(asyncio.ensure_future(coro), label)
        self._pending.append(handle)
        if s.binding:
            f.bind(s.binding, handle, force=force, line=s.line)
        self._trace(f.task, "delegate", target=label)

    async def _await(self, s: AwaitStmt, f: Frame):
        h = self._lookup(s.binding, f, s.line)
        if not isinstance(h, Handle):
            return  # already resolved
        try:
            if s.timeout_ms is not None:
                value = await asyncio.wait_for(asyncio.shield(h.fut), s.timeout_ms / 1000)
            else:
                value = await h.fut
        except asyncio.TimeoutError:
            raise self._fail(FailureKind.Timeout, f"no result from {h.label} after {s.timeout_ms}ms",
                             f, s.line, deadline_ms=s.timeout_ms)
        if h in self._pending:
            self._pending.remove(h)
        f.bind(s.binding, value, force=True)
        self._trace(f.task, "await", binding=s.binding)

    async def _guard(self, s: GuardStmt, f: Frame, producer: Stmt | None):
        if truthy(await self._eval(s.expr, f)):
            return
        a = s.action
        if isinstance(a, RaiseAction):
            raise self._fail(self._kind(a.kind, f, s.line), a.reason, f, s.line)
        if isinstance(a, FallbackAction):
            target = self._fallback_target(s.expr)
            if target is None:
                raise self._fail(FailureKind.BadOutput,
                                 "fallback needs a guard like `x != nil` or `x` to know what to assign", f, s.line)
            f.bind(target, await self._eval(a.expr, f), force=True)
            self._trace(f.task, "fallback", binding=target)
            return
        # retry
        if producer is None:
            raise self._fail(FailureKind.BadOutput, "retry has no preceding fetch/bind to re-run", f, s.line)
        reason = "guard condition false"
        for attempt in range(1, a.max + 1):
            delay = (a.delay_ms / 1000) * {"exp": 2 ** (attempt - 1), "linear": attempt, "const": 1}[a.backoff]
            await self._sleep(delay)
            f.scope["_retry"] = {"attempt": attempt, "reason": reason}
            self._trace(f.task, "retry", attempt=attempt, reason=reason)
            try:
                await self._exec(producer, f, force=True)
            except AxonFailure as e:
                if not e.failure.recoverable:
                    raise
                reason = e.failure.reason
                continue
            if truthy(await self._eval(s.expr, f)):
                f.scope.pop("_retry", None)
                return
            reason = "guard condition still false"
        f.scope.pop("_retry", None)
        raise self._fail(FailureKind.BadOutput, f"guard still failing after {a.max} retries: {reason}",
                         f, s.line, attempts=a.max)

    @staticmethod
    def _fallback_target(expr) -> str | None:
        if isinstance(expr, VarExpr):
            return expr.name
        if isinstance(expr, BinopExpr) and isinstance(expr.left, VarExpr):
            return expr.left.name
        return None

    # ----------------------------------------------------------- expressions
    def _lookup(self, name: str, f: Frame, line: int) -> Any:
        if name not in f.scope:
            raise self._fail(FailureKind.NotFound, f"no binding named '{name}'", f, line)
        return f.scope[name]

    async def _eval(self, e: Expr, f: Frame) -> Any:
        if isinstance(e, LiteralExpr):
            return e.value
        if isinstance(e, VarExpr):
            return self._lookup(e.name, f, e.line)
        if isinstance(e, ToolCall):
            args = {k: await self._eval(v, f) for k, v in e.args.items()}
            return await self.registry.call(e.tool, e.op, args)
        if isinstance(e, PipeExpr):
            return await self._pipe(e, f)
        if isinstance(e, AccessExpr):
            return self._access(await self._eval(e.base, f), e, f)
        if isinstance(e, IndexExpr):
            return self._index(await self._eval(e.base, f), await self._eval(e.index, f), e, f)
        if isinstance(e, BinopExpr):
            return self._binop(e, await self._eval(e.left, f), await self._eval(e.right, f), f)
        raise TypeError(f"unknown expression {type(e).__name__}")

    async def _pipe(self, e: PipeExpr, f: Frame) -> Any:
        src = await self._eval(e.source, f)
        extra = {k: await self._eval(v, f) for k, v in e.call.args.items()}

        def args_for(item):
            a = {"0": item}
            for k, v in extra.items():
                a[str(int(k) + 1) if k.isdigit() else k] = v
            return a

        call = lambda item: self.registry.call(e.call.tool, e.call.op, args_for(item))
        if isinstance(src, list):
            return list(await asyncio.gather(*(call(i) for i in src)))
        return await call(src)

    def _access(self, base: Any, e: AccessExpr, f: Frame) -> Any:
        if base is None:
            if e.nilsafe:
                return None
            raise self._fail(FailureKind.BadOutput, f"cannot read '.{e.attr}' of nil (use ?. to allow)", f, e.line)
        if isinstance(base, dict) and e.attr in base:
            return base[e.attr]
        if e.attr in _BUILTIN_ATTRS:
            v = _BUILTIN_ATTRS[e.attr](base)
            if v is not None:
                return v
        if isinstance(base, dict):
            return None  # missing map key reads as nil
        raise self._fail(FailureKind.BadOutput, f"{type(base).__name__} has no attribute '{e.attr}'", f, e.line)

    def _index(self, base: Any, idx: Any, e: IndexExpr, f: Frame) -> Any:
        if isinstance(base, list) and isinstance(idx, int):
            if -len(base) <= idx < len(base):
                return base[idx]
            raise self._fail(FailureKind.NotFound, f"index {idx} out of range (len {len(base)})", f, e.line)
        if isinstance(base, dict):
            return base.get(idx)
        raise self._fail(FailureKind.BadOutput, f"cannot index {type(base).__name__} with {type(idx).__name__}", f, e.line)

    def _binop(self, e: BinopExpr, a: Any, b: Any, f: Frame) -> Any:
        op = e.op
        if op == "==":
            return a == b
        if op == "!=":
            return a != b
        both_num = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b))
        both_str = isinstance(a, str) and isinstance(b, str)
        if op == "+":
            if both_num or both_str or (isinstance(a, list) and isinstance(b, list)):
                return a + b
            raise self._fail(FailureKind.BadOutput,
                             f"'+' needs matching types (no implicit coercion), got {type(a).__name__} and {type(b).__name__}", f, e.line)
        if not (both_num or both_str):
            raise self._fail(FailureKind.BadOutput,
                             f"cannot compare {type(a).__name__} {op} {type(b).__name__}", f, e.line)
        return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
