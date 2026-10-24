"""AXON AST: plain dataclasses, no behaviour."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any

Expr = Any
Stmt = Any


@dataclass
class Program:
    tasks: list["TaskNode"]


@dataclass
class TaskNode:
    name: str
    goal: str
    ctx: dict[str, Any]          # dotted path -> Expr
    stmts: list[Stmt]
    line: int = 0


# statements
@dataclass
class BindStmt:
    binding: str
    expr: Expr
    mutable: bool = False
    line: int = 0

@dataclass
class FetchStmt:               # fetch x <- @t.op(..)   |   memo x <- @t.op(..)
    binding: str
    call: "ToolCall"
    memoize: bool = False
    line: int = 0

@dataclass
class RecallStmt:
    binding: str
    query: str
    line: int = 0

@dataclass
class RankStmt:
    binding: str
    key: str
    take: int | None = None
    line: int = 0

@dataclass
class ParStmt:
    stmts: list[Stmt]
    tolerant: bool = False
    line: int = 0

@dataclass
class GuardStmt:
    expr: Expr
    action: Any
    line: int = 0

@dataclass
class EmitStmt:
    expr: Expr
    channel: str
    line: int = 0

@dataclass
class DelegateStmt:            # [x <-] delegate @agent Task(args)
    agent: str
    task: str
    args: dict[str, Expr]
    binding: str | None = None
    line: int = 0

@dataclass
class AwaitStmt:
    binding: str
    timeout_ms: int | None = None
    line: int = 0

@dataclass
class RaiseStmt:
    kind: str
    reason: str
    line: int = 0


# guard actions
@dataclass
class RetryAction:
    max: int = 3
    backoff: str = "exp"       # exp | linear | const
    delay_ms: int = 1000

@dataclass
class RaiseAction:
    kind: str
    reason: str

@dataclass
class FallbackAction:
    expr: Expr


# expressions
@dataclass
class LiteralExpr:
    value: Any
    line: int = 0

@dataclass
class VarExpr:
    name: str
    line: int = 0

@dataclass
class AccessExpr:
    base: Expr
    attr: str
    nilsafe: bool = False
    line: int = 0

@dataclass
class IndexExpr:
    base: Expr
    index: Expr
    line: int = 0

@dataclass
class BinopExpr:
    op: str
    left: Expr
    right: Expr
    line: int = 0

@dataclass
class ToolCall:
    tool: str
    op: str
    args: dict[str, Expr]      # positional keyed "0","1",..; named by name
    line: int = 0

@dataclass
class PipeExpr:
    source: Expr
    call: ToolCall
    line: int = 0
