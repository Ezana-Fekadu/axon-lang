"""
AXON lexer: source text -> flat token list with INDENT/DEDENT.

Notes
- Significant whitespace; a line inside an open ( or [ continues the
  previous statement (no NEWLINE/INDENT until the brackets close).
- Strings are single-line ("..." with \" \n \t escapes). A line-local
  triple-quoted form is accepted; multi-line strings are not supported yet.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum, auto
import re


class TK(Enum):
    TASK = auto(); GOAL = auto(); CTX = auto(); FETCH = auto(); RANK = auto()
    BY = auto(); TAKE = auto(); PAR = auto(); GUARD = auto(); ELSE = auto()
    EMIT = auto(); AS = auto(); MEMO = auto(); RECALL = auto()
    DELEGATE = auto(); AWAIT = auto(); RAISE = auto(); RETRY = auto()
    FALLBACK = auto(); TIMEOUT = auto(); MUT = auto(); TOLERANT = auto()
    NIL = auto(); TRUE = auto(); FALSE = auto()
    INT = auto(); FLOAT = auto(); STRING = auto(); IDENT = auto(); TOOL = auto()
    ARROW = auto(); PIPE = auto(); NILSAFE = auto(); DOT = auto(); COMMA = auto()
    COLON = auto(); ASSIGN = auto(); EQ = auto(); NEQ = auto(); GTE = auto()
    LTE = auto(); GT = auto(); LT = auto(); PLUS = auto()
    LPAREN = auto(); RPAREN = auto(); LBRACK = auto(); RBRACK = auto()
    NEWLINE = auto(); INDENT = auto(); DEDENT = auto(); COMMENT = auto(); EOF = auto()


KEYWORDS = {
    "task": TK.TASK, "goal": TK.GOAL, "ctx": TK.CTX, "fetch": TK.FETCH,
    "rank": TK.RANK, "by": TK.BY, "take": TK.TAKE, "par": TK.PAR,
    "guard": TK.GUARD, "else": TK.ELSE, "emit": TK.EMIT, "as": TK.AS,
    "memo": TK.MEMO, "recall": TK.RECALL, "delegate": TK.DELEGATE,
    "await": TK.AWAIT, "raise": TK.RAISE, "retry": TK.RETRY,
    "fallback": TK.FALLBACK, "timeout": TK.TIMEOUT, "mut": TK.MUT,
    "tolerant": TK.TOLERANT, "nil": TK.NIL, "true": TK.TRUE, "false": TK.FALSE,
}


@dataclass(slots=True)
class Token:
    kind: TK
    value: str
    line: int

    def __repr__(self) -> str:
        return f"Token({self.kind.name}, {self.value!r}, L{self.line})"


# Order matters: longer operators before shorter ones.
_PATTERNS = [
    ("TRIPLE", r'"""[^\n]*?"""'),
    ("STRING", r'"(?:[^"\\\n]|\\.)*"'),
    ("FLOAT", r"-?\d+\.\d+"),
    ("INT", r"-?\d+"),
    ("TOOL", r"@[A-Za-z_][A-Za-z0-9_]*"),
    ("ARROW", r"<-"),
    ("PIPE", r">>"),
    ("NILSAFE", r"\?\."),
    ("NEQ", r"!="),
    ("EQ", r"=="),
    ("GTE", r">="),
    ("LTE", r"<="),
    ("IDENT", r"[A-Za-z_][A-Za-z0-9_]*"),
    ("GT", r">"), ("LT", r"<"), ("DOT", r"\."), ("COMMA", r","),
    ("COLON", r":"), ("ASSIGN", r"="), ("PLUS", r"\+"),
    ("LPAREN", r"\("), ("RPAREN", r"\)"), ("LBRACK", r"\["), ("RBRACK", r"\]"),
    ("SPACE", r"[ \t]+"),
    ("COMMENT", r"#[^\n]*"),
    ("UNKNOWN", r"."),
]
_RE = re.compile("|".join(f"(?P<{n}>{p})" for n, p in _PATTERNS))

_SIMPLE = {
    "ARROW": TK.ARROW, "PIPE": TK.PIPE, "NILSAFE": TK.NILSAFE, "NEQ": TK.NEQ,
    "EQ": TK.EQ, "GTE": TK.GTE, "LTE": TK.LTE, "GT": TK.GT, "LT": TK.LT,
    "DOT": TK.DOT, "COMMA": TK.COMMA, "COLON": TK.COLON, "ASSIGN": TK.ASSIGN,
    "PLUS": TK.PLUS, "LPAREN": TK.LPAREN, "RPAREN": TK.RPAREN,
    "LBRACK": TK.LBRACK, "RBRACK": TK.RBRACK,
}


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")


def _lex_segment(text: str, line: int) -> list[Token]:
    out: list[Token] = []
    for m in _RE.finditer(text):
        kind, val = m.lastgroup, m.group()
        if kind == "SPACE":
            continue
        if kind == "COMMENT":
            out.append(Token(TK.COMMENT, val[1:].strip(), line))
            break
        if kind == "TRIPLE":
            out.append(Token(TK.STRING, val[3:-3], line))
        elif kind == "STRING":
            out.append(Token(TK.STRING, _unescape(val[1:-1]), line))
        elif kind == "FLOAT":
            out.append(Token(TK.FLOAT, val, line))
        elif kind == "INT":
            out.append(Token(TK.INT, val, line))
        elif kind == "TOOL":
            out.append(Token(TK.TOOL, val[1:], line))
        elif kind == "IDENT":
            out.append(Token(KEYWORDS.get(val, TK.IDENT), val, line))
        elif kind in _SIMPLE:
            out.append(Token(_SIMPLE[kind], val, line))
        else:
            raise SyntaxError(f"Unexpected character {val!r} at line {line}")
    return out


def _depth_delta(tokens: list[Token]) -> int:
    d = 0
    for t in tokens:
        if t.kind in (TK.LPAREN, TK.LBRACK):
            d += 1
        elif t.kind in (TK.RPAREN, TK.RBRACK):
            d -= 1
    return d


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    indents = [0]
    depth = 0
    line_no = 0

    for raw in source.splitlines():
        line_no += 1
        stripped = raw.lstrip(" \t")
        if not stripped:
            continue
        if stripped.startswith("#"):
            tokens.append(Token(TK.COMMENT, stripped[1:].strip(), line_no))
            continue

        if depth == 0:  # indentation only matters at statement starts
            if "\t" in raw[: len(raw) - len(stripped)]:
                raise IndentationError(f"Tab indentation at line {line_no}; use spaces")
            indent = len(raw) - len(stripped)
            if indent > indents[-1]:
                indents.append(indent)
                tokens.append(Token(TK.INDENT, "", line_no))
            else:
                while indent < indents[-1]:
                    indents.pop()
                    tokens.append(Token(TK.DEDENT, "", line_no))
                if indent != indents[-1]:
                    raise IndentationError(
                        f"Inconsistent indentation at line {line_no}")

        seg = _lex_segment(stripped, line_no)
        real = [t for t in seg if t.kind != TK.COMMENT]
        comments = [t for t in seg if t.kind == TK.COMMENT]
        tokens.extend(real)
        depth += _depth_delta(real)
        if depth < 0:
            raise SyntaxError(f"Unbalanced closing bracket at line {line_no}")
        if depth == 0 and real:
            tokens.append(Token(TK.NEWLINE, "", line_no))
        tokens.extend(comments)

    if depth != 0:
        raise SyntaxError("Unclosed bracket at end of input")
    while len(indents) > 1:
        indents.pop()
        tokens.append(Token(TK.DEDENT, "", line_no))
    tokens.append(Token(TK.EOF, "", line_no))
    return tokens
