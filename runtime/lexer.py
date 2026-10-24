"""
AXON Lexer
----------
Tokenizes AXON source into a flat list of tokens with indent/dedent handling.
"""

from __future__ import annotations
from dataclasses import dataclass
from enum import Enum, auto
import re


class TokenKind(Enum):
    # Keywords
    TASK = auto()
    GOAL = auto()
    CTX = auto()
    FETCH = auto()
    RANK = auto()
    BY = auto()
    TAKE = auto()
    PAR = auto()
    GUARD = auto()
    ELSE = auto()
    EMIT = auto()
    AS = auto()
    MEMO = auto()
    RECALL = auto()
    DELEGATE = auto()
    AWAIT = auto()
    RAISE = auto()
    RETRY = auto()
    NIL = auto()
    BOOL = auto()

    # Literals
    STRING = auto()
    INT = auto()
    FLOAT = auto()
    IDENT = auto()
    TOOL_REF = auto()    # @name

    # Operators / punctuation
    ARROW = auto()       # <-
    PIPE = auto()        # >>
    DOT = auto()
    COMMA = auto()
    EQ = auto()
    LPAREN = auto()
    RPAREN = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    GT = auto()
    LT = auto()
    PLUS = auto()
    BANG = auto()
    NEQ = auto()

    # Structure
    NEWLINE = auto()
    INDENT = auto()
    DEDENT = auto()
    COMMENT = auto()
    EOF = auto()


KEYWORDS = {
    "task": TokenKind.TASK,
    "goal": TokenKind.GOAL,
    "ctx": TokenKind.CTX,
    "fetch": TokenKind.FETCH,
    "rank": TokenKind.RANK,
    "by": TokenKind.BY,
    "take": TokenKind.TAKE,
    "par": TokenKind.PAR,
    "guard": TokenKind.GUARD,
    "else": TokenKind.ELSE,
    "emit": TokenKind.EMIT,
    "as": TokenKind.AS,
    "memo": TokenKind.MEMO,
    "recall": TokenKind.RECALL,
    "delegate": TokenKind.DELEGATE,
    "await": TokenKind.AWAIT,
    "raise": TokenKind.RAISE,
    "retry": TokenKind.RETRY,
    "nil": TokenKind.NIL,
    "true": TokenKind.BOOL,
    "false": TokenKind.BOOL,
}


@dataclass
class Token:
    kind: TokenKind
    value: str
    line: int


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    lines = source.splitlines(keepends=True)
    indent_stack = [0]
    line_num = 0

    for raw_line in lines:
        line_num += 1
        line = raw_line.rstrip("\n")

        # Skip blank lines and comments
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            if stripped.startswith("#"):
                tokens.append(Token(TokenKind.COMMENT, stripped[1:].strip(), line_num))
            continue

        # Compute indent
        indent = len(line) - len(stripped)

        if indent > indent_stack[-1]:
            indent_stack.append(indent)
            tokens.append(Token(TokenKind.INDENT, "", line_num))
        else:
            while indent < indent_stack[-1]:
                indent_stack.pop()
                tokens.append(Token(TokenKind.DEDENT, "", line_num))

        # Lex the line content
        tokens.extend(_lex_line(stripped, line_num))
        tokens.append(Token(TokenKind.NEWLINE, "", line_num))

    # Close remaining indents
    while len(indent_stack) > 1:
        indent_stack.pop()
        tokens.append(Token(TokenKind.DEDENT, "", line_num))

    tokens.append(Token(TokenKind.EOF, "", line_num))
    return tokens


_TOKEN_PATTERNS = [
    ("FLOAT",   r"\d+\.\d+"),
    ("INT",     r"\d+"),
    ("STRING",  r'"[^"]*"'),
    ("TOOL",    r"@[a-zA-Z_][a-zA-Z0-9_]*"),
    ("ARROW",   r"<-"),
    ("PIPE",    r">>"),
    ("NEQ",     r"!="),
    ("IDENT",   r"[a-zA-Z_][a-zA-Z0-9_]*"),
    ("DOT",     r"\."),
    ("COMMA",   r","),
    ("EQ",      r"="),
    ("LPAREN",  r"\("),
    ("RPAREN",  r"\)"),
    ("LBRACK",  r"\["),
    ("RBRACK",  r"\]"),
    ("GT",      r">"),
    ("LT",      r"<"),
    ("PLUS",    r"\+"),
    ("COLON",   r":"),
    ("SPACE",   r"\s+"),
    ("COMMENT", r"#.*"),
]

_MASTER_RE = re.compile(
    "|".join(f"(?P<{name}>{pat})" for name, pat in _TOKEN_PATTERNS)
)


def _lex_line(line: str, line_num: int) -> list[Token]:
    tokens = []
    for m in _MASTER_RE.finditer(line):
        kind_str = m.lastgroup
        val = m.group()

        if kind_str in ("SPACE", "COMMENT"):
            continue

        if kind_str == "STRING":
            tokens.append(Token(TokenKind.STRING, val[1:-1], line_num))
        elif kind_str == "FLOAT":
            tokens.append(Token(TokenKind.FLOAT, val, line_num))
        elif kind_str == "INT":
            tokens.append(Token(TokenKind.INT, val, line_num))
        elif kind_str == "TOOL":
            tokens.append(Token(TokenKind.TOOL_REF, val[1:], line_num))  # strip @
        elif kind_str == "ARROW":
            tokens.append(Token(TokenKind.ARROW, val, line_num))
        elif kind_str == "PIPE":
            tokens.append(Token(TokenKind.PIPE, val, line_num))
        elif kind_str == "NEQ":
            tokens.append(Token(TokenKind.NEQ, val, line_num))
        elif kind_str == "IDENT":
            kw_kind = KEYWORDS.get(val)
            if kw_kind == TokenKind.GOAL:
                # goal: is always followed by colon; emit as GOAL
                tokens.append(Token(TokenKind.GOAL, val, line_num))
            elif kw_kind == TokenKind.CTX:
                tokens.append(Token(TokenKind.CTX, val, line_num))
            elif kw_kind:
                tokens.append(Token(kw_kind, val, line_num))
            else:
                tokens.append(Token(TokenKind.IDENT, val, line_num))
        elif kind_str == "COLON":
            pass  # consumed as part of goal/ctx keyword handling
        elif kind_str == "DOT":
            tokens.append(Token(TokenKind.DOT, val, line_num))
        elif kind_str == "COMMA":
            tokens.append(Token(TokenKind.COMMA, val, line_num))
        elif kind_str == "EQ":
            tokens.append(Token(TokenKind.EQ, val, line_num))
        elif kind_str == "LPAREN":
            tokens.append(Token(TokenKind.LPAREN, val, line_num))
        elif kind_str == "RPAREN":
            tokens.append(Token(TokenKind.RPAREN, val, line_num))
        elif kind_str == "LBRACK":
            tokens.append(Token(TokenKind.LBRACKET, val, line_num))
        elif kind_str == "RBRACK":
            tokens.append(Token(TokenKind.RBRACKET, val, line_num))
        elif kind_str == "GT":
            tokens.append(Token(TokenKind.GT, val, line_num))
        elif kind_str == "LT":
            tokens.append(Token(TokenKind.LT, val, line_num))
        elif kind_str == "PLUS":
            tokens.append(Token(TokenKind.PLUS, val, line_num))
        else:
            raise SyntaxError(f"Unknown character {val!r} at line {line_num}")

    return tokens
