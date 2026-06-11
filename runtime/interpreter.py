"""
AXON Reference Interpreter
---------------------------
A minimal tree-walk interpreter for AXON programs.
Demonstrates the execution model; not optimised for production use.

Usage:
    python interpreter.py examples/research.axon
"""

from __future__ import annotations
import asyncio
import sys
from dataclasses import dataclass, field
from typing import Any

from lexer import tokenize, Token, TokenKind
from tools import ToolRegistry, Failure, FailureKind


# ---------------------------------------------------------------------------
# AST nodes
# ---------------------------------------------------------------------------

@dataclass
class TaskNode:
    name: str
    goal: str
    ctx: dict[str, Any]
    stmts: list[Any]


@dataclass
class FetchStmt:
    binding: str
    tool: str
    op: str
    args: dict[str, Any]
    memoize: bool = False


@dataclass
class RankStmt:
    binding: str
    key: str
    take: int | None


@dataclass
class ParStmt:
    stmts: list[Any]
    tolerant: bool = False


@dataclass
class GuardStmt:
    expr: Any
    action: str          # "retry" | "raise" | "fallback"
    action_arg: Any      # RetryOpts | FailureKind | expr


@dataclass
class EmitStmt:
    expr: Any
    channel: str         # "result" | "side_effect"


@dataclass
class DelegateStmt:
    agent: str
    task_name: str
    args: dict[str, Any]
    binding: str | None = None


@dataclass
class AwaitStmt:
    binding: str
    timeout_ms: int | None


@dataclass
class RaiseStmt:
    kind: str
    reason: str


@dataclass
class RetryOpts:
    max: int = 3
    backoff: str = "exp"
    delay_ms: int = 1000


# ---------------------------------------------------------------------------
# Parser (recursive descent)
# ---------------------------------------------------------------------------

class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> Token:
        return self.tokens[self.pos]

    def consume(self, kind: TokenKind | None = None) -> Token:
        tok = self.tokens[self.pos]
        if kind and tok.kind != kind:
            raise SyntaxError(f"Expected {kind}, got {tok.kind} ({tok.value!r}) at line {tok.line}")
        self.pos += 1
        return tok

    def parse_program(self) -> list[TaskNode]:
        tasks = []
        while self.peek().kind != TokenKind.EOF:
            tasks.append(self.parse_task())
        return tasks

    def parse_task(self) -> TaskNode:
        self.consume(TokenKind.TASK)
        name = self.consume(TokenKind.IDENT).value
        self.consume(TokenKind.NEWLINE)
        self.consume(TokenKind.INDENT)

        goal = ""
        ctx = {}
        if self.peek().kind == TokenKind.GOAL:
            self.consume()
            goal = self.consume(TokenKind.STRING).value
            self.consume(TokenKind.NEWLINE)
        if self.peek().kind == TokenKind.CTX:
            self.consume()
            ctx = self.parse_ctx()
            self.consume(TokenKind.NEWLINE)

        stmts = []
        while self.peek().kind not in (TokenKind.DEDENT, TokenKind.EOF):
            stmts.append(self.parse_stmt())

        self.consume(TokenKind.DEDENT)
        return TaskNode(name=name, goal=goal, ctx=ctx, stmts=stmts)

    def parse_stmt(self):
        tok = self.peek()

        if tok.kind in (TokenKind.FETCH, TokenKind.MEMO):
            memoize = tok.kind == TokenKind.MEMO
            self.consume()
            binding = self.consume(TokenKind.IDENT).value
            self.consume(TokenKind.ARROW)
            tool, op, args = self.parse_tool_call()
            self.consume(TokenKind.NEWLINE)
            return FetchStmt(binding=binding, tool=tool, op=op, args=args, memoize=memoize)

        if tok.kind == TokenKind.RANK:
            self.consume()
            binding = self.consume(TokenKind.IDENT).value
            self.consume(TokenKind.BY)
            key = self.consume(TokenKind.IDENT).value
            take = None
            if self.peek().kind == TokenKind.TAKE:
                self.consume()
                take = int(self.consume(TokenKind.INT).value)
            self.consume(TokenKind.NEWLINE)
            return RankStmt(binding=binding, key=key, take=take)

        if tok.kind == TokenKind.PAR:
            self.consume()
            tolerant = False
            if self.peek().kind == TokenKind.IDENT and self.peek().value == "tolerant":
                self.consume()
                tolerant = True
            self.consume(TokenKind.NEWLINE)
            self.consume(TokenKind.INDENT)
            stmts = []
            while self.peek().kind != TokenKind.DEDENT:
                stmts.append(self.parse_stmt())
            self.consume(TokenKind.DEDENT)
            return ParStmt(stmts=stmts, tolerant=tolerant)

        if tok.kind == TokenKind.GUARD:
            return self.parse_guard()

        if tok.kind == TokenKind.EMIT:
            self.consume()
            expr = self.parse_expr()
            self.consume(TokenKind.AS)
            channel = self.consume(TokenKind.IDENT).value
            self.consume(TokenKind.NEWLINE)
            return EmitStmt(expr=expr, channel=channel)

        if tok.kind == TokenKind.RAISE:
            self.consume()
            kind = self.consume(TokenKind.IDENT).value
            reason = self.consume(TokenKind.STRING).value
            self.consume(TokenKind.NEWLINE)
            return RaiseStmt(kind=kind, reason=reason)

        if tok.kind == TokenKind.DELEGATE:
            self.consume()
            agent = self.consume(TokenKind.TOOL_REF).value
            task_name = self.consume(TokenKind.IDENT).value
            args = {}
            if self.peek().kind == TokenKind.LPAREN:
                self.consume()
                args = self.parse_arg_list()
                self.consume(TokenKind.RPAREN)
            self.consume(TokenKind.NEWLINE)
            return DelegateStmt(agent=agent, task_name=task_name, args=args)

        raise SyntaxError(f"Unexpected token {tok.kind} ({tok.value!r}) at line {tok.line}")

    def parse_guard(self) -> GuardStmt:
        self.consume(TokenKind.GUARD)
        expr = self.parse_expr()
        self.consume(TokenKind.ELSE)
        action_tok = self.peek()
        if action_tok.kind == TokenKind.RETRY:
            self.consume()
            opts = RetryOpts()
            if self.peek().kind == TokenKind.LPAREN:
                self.consume()
                opts = self.parse_retry_opts()
                self.consume(TokenKind.RPAREN)
            self.consume(TokenKind.NEWLINE)
            return GuardStmt(expr=expr, action="retry", action_arg=opts)
        if action_tok.kind == TokenKind.RAISE:
            self.consume()
            kind = self.consume(TokenKind.IDENT).value
            reason = self.consume(TokenKind.STRING).value
            self.consume(TokenKind.NEWLINE)
            return GuardStmt(expr=expr, action="raise", action_arg=(kind, reason))
        if action_tok.value == "fallback":
            self.consume()
            self.consume(TokenKind.LPAREN)
            fallback_expr = self.parse_expr()
            self.consume(TokenKind.RPAREN)
            self.consume(TokenKind.NEWLINE)
            return GuardStmt(expr=expr, action="fallback", action_arg=fallback_expr)
        raise SyntaxError(f"Unknown guard action at line {action_tok.line}")

    def parse_retry_opts(self) -> RetryOpts:
        opts = RetryOpts()
        while self.peek().kind != TokenKind.RPAREN:
            key = self.consume(TokenKind.IDENT).value
            self.consume(TokenKind.EQ)
            if key == "max":
                opts.max = int(self.consume(TokenKind.INT).value)
            elif key == "backoff":
                opts.backoff = self.consume(TokenKind.IDENT).value
            elif key == "delay":
                opts.delay_ms = self.parse_duration()
            if self.peek().kind == TokenKind.COMMA:
                self.consume()
        return opts

    def parse_duration(self) -> int:
        val = int(self.consume(TokenKind.INT).value)
        unit = self.consume(TokenKind.IDENT).value
        multipliers = {"ms": 1, "s": 1000, "m": 60000, "h": 3600000}
        return val * multipliers.get(unit, 1000)

    def parse_tool_call(self):
        tool = self.consume(TokenKind.TOOL_REF).value
        self.consume(TokenKind.DOT)
        op = self.consume(TokenKind.IDENT).value
        self.consume(TokenKind.LPAREN)
        args = self.parse_arg_list()
        self.consume(TokenKind.RPAREN)
        return tool, op, args

    def parse_arg_list(self) -> dict[str, Any]:
        args = {}
        positional = 0
        while self.peek().kind != TokenKind.RPAREN:
            if (self.peek().kind == TokenKind.IDENT
                    and self.tokens[self.pos + 1].kind == TokenKind.EQ):
                key = self.consume(TokenKind.IDENT).value
                self.consume(TokenKind.EQ)
                args[key] = self.parse_primary()
            else:
                args[str(positional)] = self.parse_primary()
                positional += 1
            if self.peek().kind == TokenKind.COMMA:
                self.consume()
        return args

    def parse_expr(self):
        return self.parse_primary()

    def parse_primary(self):
        tok = self.peek()
        if tok.kind == TokenKind.STRING:
            self.consume()
            return tok.value
        if tok.kind == TokenKind.INT:
            self.consume()
            return int(tok.value)
        if tok.kind == TokenKind.FLOAT:
            self.consume()
            return float(tok.value)
        if tok.kind == TokenKind.BOOL:
            self.consume()
            return tok.value == "true"
        if tok.kind == TokenKind.NIL:
            self.consume()
            return None
        if tok.kind == TokenKind.IDENT:
            self.consume()
            return ("var", tok.value)
        if tok.kind == TokenKind.TOOL_REF:
            tool, op, args = self.parse_tool_call()
            return ("tool_call", tool, op, args)
        raise SyntaxError(f"Unexpected token in expr: {tok.kind} at line {tok.line}")

    def parse_ctx(self) -> dict[str, Any]:
        ctx = {}
        # simplified: parse key.path = value pairs
        while self.peek().kind != TokenKind.NEWLINE:
            key_parts = [self.consume(TokenKind.IDENT).value]
            while self.peek().kind == TokenKind.DOT:
                self.consume()
                key_parts.append(self.consume(TokenKind.IDENT).value)
            self.consume(TokenKind.EQ)
            val = self.parse_primary()
            ctx[".".join(key_parts)] = val
            if self.peek().kind == TokenKind.COMMA:
                self.consume()
        return ctx


# ---------------------------------------------------------------------------
# Interpreter
# ---------------------------------------------------------------------------

class AxonError(Exception):
    def __init__(self, failure: Failure):
        self.failure = failure
        super().__init__(str(failure))


class Interpreter:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry
        self.memo_cache: dict[str, Any] = {}

    async def run_task(self, task: TaskNode, env: dict[str, Any] | None = None) -> Any:
        scope = dict(env or {})
        scope.update({k: v for k, v in task.ctx.items()})
        result = None
        last_fetch: FetchStmt | None = None

        for stmt in task.stmts:
            result, last_fetch = await self._exec(stmt, scope, last_fetch)

        return result

    async def _exec(self, stmt, scope: dict, last_fetch) -> tuple[Any, Any]:
        if isinstance(stmt, FetchStmt):
            val = await self._fetch(stmt, scope)
            scope[stmt.binding] = val
            return val, stmt

        if isinstance(stmt, RankStmt):
            items = scope[stmt.binding]
            if isinstance(items, list):
                items = sorted(items, key=lambda x: x.get(stmt.key, 0), reverse=True)
                if stmt.take:
                    items = items[:stmt.take]
            scope[stmt.binding] = items
            return items, last_fetch

        if isinstance(stmt, ParStmt):
            tasks = [self._exec(s, scope, last_fetch) for s in stmt.stmts]
            if stmt.tolerant:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for s, r in zip(stmt.stmts, results):
                    if isinstance(s, FetchStmt):
                        scope[s.binding] = None if isinstance(r, Exception) else r[0]
            else:
                results = await asyncio.gather(*tasks)
                for s, (val, _) in zip(stmt.stmts, results):
                    if isinstance(s, FetchStmt):
                        scope[s.binding] = val
            return None, last_fetch

        if isinstance(stmt, GuardStmt):
            val = self._eval(stmt.expr, scope)
            if not val:
                if stmt.action == "retry" and last_fetch:
                    return await self._retry(last_fetch, scope, stmt.action_arg), last_fetch
                if stmt.action == "raise":
                    kind, reason = stmt.action_arg
                    raise AxonError(Failure(
                        kind=FailureKind[kind],
                        reason=reason,
                        step="guard",
                        recoverable=False,
                    ))
                if stmt.action == "fallback":
                    return self._eval(stmt.action_arg, scope), last_fetch
            return val, last_fetch

        if isinstance(stmt, EmitStmt):
            val = self._eval(stmt.expr, scope)
            return val, last_fetch

        if isinstance(stmt, RaiseStmt):
            raise AxonError(Failure(
                kind=FailureKind[stmt.kind],
                reason=stmt.reason,
                step="raise",
                recoverable=False,
            ))

        return None, last_fetch

    async def _fetch(self, stmt: FetchStmt, scope: dict) -> Any:
        resolved_args = {k: self._eval(v, scope) for k, v in stmt.args.items()}

        if stmt.memoize:
            cache_key = f"{stmt.tool}.{stmt.op}:{resolved_args}"
            if cache_key in self.memo_cache:
                return self.memo_cache[cache_key]

        result = await self.registry.call(stmt.tool, stmt.op, resolved_args)

        if stmt.memoize:
            self.memo_cache[cache_key] = result

        return result

    async def _retry(self, stmt: FetchStmt, scope: dict, opts: RetryOpts) -> Any:
        delay = opts.delay_ms / 1000
        for attempt in range(opts.max):
            try:
                return await self._fetch(stmt, scope)
            except AxonError as e:
                if not e.failure.recoverable or attempt == opts.max - 1:
                    raise
                if opts.backoff == "exp":
                    delay *= 2
                await asyncio.sleep(delay)
        raise AxonError(Failure(
            kind=FailureKind.Timeout,
            reason=f"Exhausted {opts.max} retries",
            step=f"fetch {stmt.binding}",
            recoverable=False,
        ))

    def _eval(self, expr, scope: dict) -> Any:
        if isinstance(expr, tuple):
            if expr[0] == "var":
                return scope.get(expr[1])
            if expr[0] == "tool_call":
                _, tool, op, args = expr
                resolved = {k: self._eval(v, scope) for k, v in args.items()}
                return asyncio.get_event_loop().run_until_complete(
                    self.registry.call(tool, op, resolved)
                )
        return expr


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def main(path: str):
    with open(path) as f:
        source = f.read()

    tokens = tokenize(source)
    parser = Parser(tokens)
    tasks = parser.parse_program()

    registry = ToolRegistry()
    interpreter = Interpreter(registry)

    for task in tasks:
        print(f"[axon] running task: {task.name}")
        try:
            result = await interpreter.run_task(task)
            print(f"[axon] result: {result}")
        except AxonError as e:
            print(f"[axon] FAILED: {e.failure}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python interpreter.py <file.axon>")
        sys.exit(1)
    asyncio.run(main(sys.argv[1]))
