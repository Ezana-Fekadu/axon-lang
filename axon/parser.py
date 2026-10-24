"""AXON parser: recursive descent over the lexer's token list."""
from __future__ import annotations
from typing import Any

from .lexer import TK, Token, tokenize
from .ast_nodes import *


class ParseError(SyntaxError):
    def __init__(self, msg: str, line: int):
        super().__init__(f"{msg} (line {line})")
        self.line = line


_DURATION = {"ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000}
_COMPARE = (TK.EQ, TK.NEQ, TK.GT, TK.LT, TK.GTE, TK.LTE)


def parse(source: str) -> Program:
    return Parser(tokenize(source)).parse_program()


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    # -- helpers ---------------------------------------------------------
    def peek(self, n: int = 0) -> Token:
        i = self.pos + n
        return self.tokens[i] if i < len(self.tokens) else self.tokens[-1]

    def at(self, *kinds: TK) -> bool:
        return self.peek().kind in kinds

    def take(self, *kinds: TK) -> Token:
        tok = self.peek()
        if kinds and tok.kind not in kinds:
            want = " or ".join(k.name for k in kinds)
            raise ParseError(f"Expected {want}, got {tok.kind.name} ({tok.value!r})", tok.line)
        self.pos += 1
        return tok

    def skip_comments(self):
        while self.at(TK.COMMENT):
            self.pos += 1

    def skip_blank(self):
        while self.at(TK.NEWLINE, TK.COMMENT):
            self.pos += 1

    def end_stmt(self):
        if self.at(TK.NEWLINE):
            self.take(TK.NEWLINE)
        elif not self.at(TK.DEDENT, TK.EOF, TK.COMMENT):
            tok = self.peek()
            raise ParseError(f"Unexpected {tok.kind.name} ({tok.value!r}) after statement", tok.line)

    def open_block(self):
        self.end_stmt()
        self.skip_comments()
        self.take(TK.INDENT)

    # -- program / task --------------------------------------------------
    def parse_program(self) -> Program:
        self.skip_blank()
        tasks = []
        while not self.at(TK.EOF):
            tasks.append(self.parse_task())
            self.skip_blank()
        if not tasks:
            raise ParseError("Program contains no tasks", 1)
        return Program(tasks)

    def parse_task(self) -> TaskNode:
        line = self.take(TK.TASK).line
        name = self.take(TK.IDENT).value
        self.open_block()
        self.skip_comments()
        goal = ""
        if self.at(TK.GOAL):
            self.take(TK.GOAL); self.take(TK.COLON)
            goal = self.take(TK.STRING).value
            self.end_stmt(); self.skip_comments()
        ctx: dict[str, Any] = {}
        if self.at(TK.CTX):
            self.take(TK.CTX); self.take(TK.COLON)
            ctx = self.parse_ctx()
            self.end_stmt(); self.skip_comments()
        stmts = self.parse_block()
        self.take(TK.DEDENT)
        return TaskNode(name, goal, ctx, stmts, line)

    def parse_ctx(self) -> dict[str, Any]:
        pairs: dict[str, Any] = {}
        while not self.at(TK.NEWLINE, TK.EOF):
            parts = [self.take(TK.IDENT).value]
            while self.at(TK.DOT):
                self.take(TK.DOT)
                parts.append(self.take(TK.IDENT).value)
            self.take(TK.ASSIGN)
            pairs[".".join(parts)] = self.parse_expr()
            if self.at(TK.COMMA):
                self.take(TK.COMMA)
        return pairs

    def parse_block(self) -> list[Stmt]:
        stmts: list[Stmt] = []
        self.skip_comments()
        while not self.at(TK.DEDENT, TK.EOF):
            stmts.append(self.parse_stmt())
            self.skip_comments()
        return stmts

    # -- statements ------------------------------------------------------
    def parse_stmt(self) -> Stmt:
        self.skip_comments()
        tok = self.peek()
        line, k = tok.line, tok.kind

        if k in (TK.FETCH, TK.MEMO):
            self.take()
            binding = self.take(TK.IDENT).value
            self.take(TK.ARROW)
            call = self.parse_tool_call()
            self.end_stmt()
            return FetchStmt(binding, call, memoize=(k == TK.MEMO), line=line)
        if k == TK.MUT:
            self.take()
            binding = self.take(TK.IDENT).value
            self.take(TK.ARROW)
            expr = self.parse_expr()
            self.end_stmt()
            return BindStmt(binding, expr, mutable=True, line=line)
        if k == TK.RANK:
            self.take()
            binding = self.take(TK.IDENT).value
            self.take(TK.BY)
            key = self.take(TK.IDENT).value
            n = None
            if self.at(TK.TAKE):
                self.take()
                n = int(self.take(TK.INT).value)
            self.end_stmt()
            return RankStmt(binding, key, n, line)
        if k == TK.PAR:
            self.take()
            tolerant = bool(self.at(TK.TOLERANT) and self.take())
            self.open_block()
            body = self.parse_block()
            self.take(TK.DEDENT)
            return ParStmt(body, tolerant, line)
        if k == TK.GUARD:
            self.take()
            expr = self.parse_expr()
            self.take(TK.ELSE)
            action = self.parse_guard_action()
            self.end_stmt()
            return GuardStmt(expr, action, line)
        if k == TK.EMIT:
            self.take()
            expr = self.parse_expr()
            self.take(TK.AS)
            channel = self.take(TK.IDENT).value
            self.end_stmt()
            return EmitStmt(expr, channel, line)
        if k == TK.RAISE:
            self.take()
            kind = self.take(TK.IDENT).value
            reason = self.take(TK.STRING).value
            self.end_stmt()
            return RaiseStmt(kind, reason, line)
        if k == TK.DELEGATE:
            return self.parse_delegate(None, line)
        if k == TK.AWAIT:
            self.take()
            binding = self.take(TK.IDENT).value
            timeout = None
            if self.at(TK.TIMEOUT):
                self.take()
                timeout = self.parse_duration()
            self.end_stmt()
            return AwaitStmt(binding, timeout, line)
        if k == TK.IDENT and self.peek(1).kind == TK.ARROW:
            binding = self.take().value
            self.take(TK.ARROW)
            if self.at(TK.RECALL):
                self.take()
                query = self.take(TK.STRING).value
                self.end_stmt()
                return RecallStmt(binding, query, line)
            if self.at(TK.DELEGATE):
                return self.parse_delegate(binding, line)
            expr = self.parse_expr()
            self.end_stmt()
            return BindStmt(binding, expr, line=line)
        raise ParseError(f"Unexpected {tok.kind.name} ({tok.value!r})", tok.line)

    def parse_delegate(self, binding: str | None, line: int) -> DelegateStmt:
        self.take(TK.DELEGATE)
        agent = self.take(TK.TOOL).value
        task = self.take(TK.IDENT).value
        args: dict[str, Expr] = {}
        if self.at(TK.LPAREN):
            self.take()
            args = self.parse_args()
            self.take(TK.RPAREN)
        self.end_stmt()
        return DelegateStmt(agent, task, args, binding, line)

    def parse_guard_action(self):
        tok = self.peek()
        if tok.kind == TK.RETRY:
            self.take()
            opts = RetryAction()
            if self.at(TK.LPAREN):
                self.take()
                while not self.at(TK.RPAREN):
                    key = self.take(TK.IDENT).value
                    self.take(TK.ASSIGN)
                    if key == "max":
                        opts.max = int(self.take(TK.INT).value)
                    elif key == "backoff":
                        opts.backoff = self.take(TK.IDENT).value
                        if opts.backoff not in ("exp", "linear", "const"):
                            raise ParseError(f"Unknown backoff {opts.backoff!r}", tok.line)
                    elif key == "delay":
                        opts.delay_ms = self.parse_duration()
                    else:
                        raise ParseError(f"Unknown retry option {key!r}", tok.line)
                    if self.at(TK.COMMA):
                        self.take()
                self.take(TK.RPAREN)
            return opts
        if tok.kind == TK.RAISE:
            self.take()
            kind = self.take(TK.IDENT).value
            return RaiseAction(kind, self.take(TK.STRING).value)
        if tok.kind == TK.FALLBACK:
            self.take(); self.take(TK.LPAREN)
            expr = self.parse_expr()
            self.take(TK.RPAREN)
            return FallbackAction(expr)
        raise ParseError(f"Expected retry/raise/fallback, got {tok.kind.name}", tok.line)

    def parse_duration(self) -> int:
        n = int(self.take(TK.INT).value)
        unit = self.take(TK.IDENT)
        if unit.value not in _DURATION:
            raise ParseError(f"Unknown duration unit {unit.value!r}", unit.line)
        return n * _DURATION[unit.value]

    # -- tool calls / args ----------------------------------------------
    def parse_tool_call(self, parens_optional: bool = False) -> ToolCall:
        line = self.peek().line
        tool = self.take(TK.TOOL).value
        self.take(TK.DOT)
        op = self.take(TK.IDENT).value
        args: dict[str, Expr] = {}
        if self.at(TK.LPAREN):
            self.take()
            args = self.parse_args()
            self.take(TK.RPAREN)
        elif not parens_optional:
            raise ParseError("Tool call requires parentheses", line)
        return ToolCall(tool, op, args, line)

    def parse_args(self) -> dict[str, Expr]:
        args: dict[str, Expr] = {}
        pos = 0
        while not self.at(TK.RPAREN, TK.EOF):
            if self.at(TK.IDENT) and self.peek(1).kind == TK.ASSIGN:
                key = self.take().value
                self.take(TK.ASSIGN)
                args[key] = self.parse_expr()
            else:
                args[str(pos)] = self.parse_expr()
                pos += 1
            if self.at(TK.COMMA):
                self.take()
        return args

    # -- expressions (lowest -> highest precedence) ---------------------
    def parse_expr(self) -> Expr:
        left = self.parse_compare()
        while self.at(TK.PIPE):
            line = self.take().line
            left = PipeExpr(left, self.parse_tool_call(parens_optional=True), line)
        return left

    def parse_compare(self) -> Expr:
        left = self.parse_add()
        while self.at(*_COMPARE):
            op = self.take()
            left = BinopExpr(op.value, left, self.parse_add(), op.line)
        return left

    def parse_add(self) -> Expr:
        left = self.parse_postfix()
        while self.at(TK.PLUS):
            op = self.take()
            left = BinopExpr("+", left, self.parse_postfix(), op.line)
        return left

    def parse_postfix(self) -> Expr:
        e = self.parse_primary()
        while True:
            if self.at(TK.NILSAFE, TK.DOT):
                t = self.take()
                e = AccessExpr(e, self.take(TK.IDENT).value, t.kind == TK.NILSAFE, t.line)
            elif self.at(TK.LBRACK):
                line = self.take().line
                idx = self.parse_expr()
                self.take(TK.RBRACK)
                e = IndexExpr(e, idx, line)
            else:
                return e

    def parse_primary(self) -> Expr:
        t = self.peek()
        if t.kind == TK.STRING:
            self.take(); return LiteralExpr(t.value, t.line)
        if t.kind == TK.INT:
            self.take(); return LiteralExpr(int(t.value), t.line)
        if t.kind == TK.FLOAT:
            self.take(); return LiteralExpr(float(t.value), t.line)
        if t.kind in (TK.TRUE, TK.FALSE):
            self.take(); return LiteralExpr(t.kind == TK.TRUE, t.line)
        if t.kind == TK.NIL:
            self.take(); return LiteralExpr(None, t.line)
        if t.kind == TK.IDENT:
            self.take(); return VarExpr(t.value, t.line)
        if t.kind == TK.TOOL:
            return self.parse_tool_call()
        if t.kind == TK.LPAREN:
            self.take()
            e = self.parse_expr()
            self.take(TK.RPAREN)
            return e
        raise ParseError(f"Unexpected {t.kind.name} ({t.value!r}) in expression", t.line)
