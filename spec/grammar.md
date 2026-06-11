# AXON Grammar Specification (EBNF)

## Top-level

```ebnf
program      ::= task+
task         ::= "task" IDENT NEWLINE INDENT task_header stmt+ DEDENT
task_header  ::= goal_line ctx_line?
goal_line    ::= "goal:" string NEWLINE
ctx_line     ::= "ctx:" assignment ("," assignment)* NEWLINE
```

## Statements

```ebnf
stmt         ::= fetch_stmt
               | rank_stmt
               | par_stmt
               | guard_stmt
               | emit_stmt
               | memo_stmt
               | recall_stmt
               | delegate_stmt
               | await_stmt
               | raise_stmt
               | retry_stmt
               | binding_stmt
               | comment

fetch_stmt   ::= "fetch" IDENT "<-" tool_call NEWLINE
binding_stmt ::= IDENT "<-" expr NEWLINE
               | "mut" IDENT "<-" expr NEWLINE

rank_stmt    ::= "rank" IDENT "by" IDENT ("take" INT)? NEWLINE

par_stmt     ::= "par" ("tolerant")? NEWLINE INDENT stmt+ DEDENT

guard_stmt   ::= "guard" expr "else" guard_action NEWLINE
guard_action ::= "retry" ("(" retry_opts ")")?
               | "raise" failure_type string?
               | "fallback" "(" expr ")"

emit_stmt    ::= "emit" expr "as" ("result" | "side_effect") NEWLINE

memo_stmt    ::= "memo" IDENT "<-" tool_call NEWLINE
recall_stmt  ::= IDENT "<-" "recall" string NEWLINE

delegate_stmt ::= "delegate" tool_ref IDENT ("(" arg_list ")")? NEWLINE
await_stmt   ::= "await" IDENT ("timeout" duration)? NEWLINE

raise_stmt   ::= "raise" failure_type string NEWLINE
retry_stmt   ::= "retry" ("(" retry_opts ")")? NEWLINE

comment      ::= "#" .* NEWLINE
```

## Expressions

```ebnf
expr         ::= pipe_expr
pipe_expr    ::= primary (">>" tool_ref)*
primary      ::= tool_call
               | access_expr
               | string
               | INT
               | FLOAT
               | BOOL
               | "nil"
               | "(" expr ")"
               | primary "+" primary

access_expr  ::= IDENT ("." IDENT | "?." IDENT | "[" expr "]")*

tool_call    ::= tool_ref "." IDENT "(" arg_list? ")"
tool_ref     ::= "@" IDENT

arg_list     ::= arg ("," arg)*
arg          ::= expr | IDENT "=" expr

assignment   ::= access_expr "=" expr
```

## Retry options

```ebnf
retry_opts   ::= retry_opt ("," retry_opt)*
retry_opt    ::= "max" "=" INT
               | "backoff" "=" ("linear" | "exp" | "const")
               | "delay" "=" duration
```

## Failure types

```ebnf
failure_type ::= "NotFound" | "Timeout" | "RateLimit"
               | "AuthError" | "BadOutput" | "Ambiguous"
```

## Lexical rules

```ebnf
IDENT    ::= [a-zA-Z_][a-zA-Z0-9_]*
INT      ::= [0-9]+
FLOAT    ::= [0-9]+ "." [0-9]+
BOOL     ::= "true" | "false"
string   ::= '"' [^"]* '"'
duration ::= INT ("s" | "ms" | "m" | "h")
NEWLINE  ::= "\n"
INDENT   ::= (increase in indentation level, 2 or 4 spaces)
DEDENT   ::= (decrease in indentation level)
```

## Indentation rules

AXON uses significant whitespace (like Python). The canonical indent is 2 spaces.
`par` blocks and `task` bodies open a new indent level.
Mixed tabs/spaces are a parse error.

## Notes

- Bindings are immutable by default. `mut` prefix allows reassignment.
- `par tolerant` — if any branch raises a recoverable error, that branch returns `nil` and execution continues.
- `memo` keys are computed from the tool name, operation, and argument values. Changing any argument invalidates the cache.
- `recall` performs a semantic search over the agent's memory store; the query string is embedded and matched by cosine similarity.
