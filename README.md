# AXON: Agent eXecution and Orchestration Notation

A small language for writing AI-agent programs: tool calls, concurrency, retries,
memory and delegation are language constructs, and every failure is typed.

> **Status: experimental (v0.1).** The language runs and is tested against stub
> tools. It has **not** been benchmarked, the tool library is stubs only, and the
> syntax may change. See [Implementation status](#implementation-status).

```axon
task ResearchAndDraft
  goal: "Summarize the 3 most-cited papers on diffusion models"
  ctx: user.prefs.style = "concise"

  fetch papers <- @scholar.search("diffusion models", top=10)
  rank papers by citations take 3

  par
    s1 <- @llm.summarize(papers[0])
    s2 <- @llm.summarize(papers[1])
    s3 <- @llm.summarize(papers[2])

  draft <- @llm.compose(s1, s2, s3)
  guard draft.word_count > 100 else retry(max=2, backoff=exp)
  emit draft as result
```

## Try it

```bash
pip install -e .[dev]
python -m axon examples/research.axon          # run with stub tools
python -m axon examples/memory.axon --trace    # structured trace on stderr
python -m axon examples/multi_agent.axon --check
python -m pytest
```

## Core ideas

| Construct | Meaning |
|-----------|---------|
| `task` / `goal:` / `ctx:` | A unit of work, its intent in plain language, and default inputs |
| `fetch x <- @tool.op(..)` | Call a tool and bind the result |
| `par` / `par tolerant` | Each statement is a concurrent branch; `tolerant` turns a failed branch into `nil` |
| `guard cond else retry / raise / fallback` | Check a condition; re-run the last fetch, raise a typed failure, or substitute a default |
| `x <- delegate @agent Task(..)` + `await x timeout 30s` | Non-blocking sub-task, resolved on `await` |
| `memo` / `x <- recall "query"` | Cache a call for the session / read from memory (nil on miss) |
| `a >> @tool.op` | Map a list through a tool concurrently |
| `?.` | Nil-safe access |
| `emit v as result \| side_effect` | Declare outputs |

Bindings are immutable unless declared `mut`. There is no implicit coercion:
`"a" + 1` is a `BadOutput` failure. Details live in [`spec/`](spec/).

## Layout

```
axon/            lexer, parser, AST, interpreter, tool registry, CLI
spec/            grammar, types, failure catalogue
examples/        three runnable programs
tests/           pytest suite (lexer, parser, semantics, failure paths, examples)
```

## Implementation status

| Area | State |
|------|-------|
| Lexer, parser, interpreter | Implemented, 29 tests |
| `par`, `par tolerant`, `delegate`/`await`, `memo`, `retry`, `fallback`, pipe, `mut` | Implemented and tested |
| Structured trace (`--trace`) | Implemented (basic events) |
| Real tools (`@llm`, `@web`, ...) | **Stubs only**: register your own with `ToolRegistry.register` |
| Static type checking | Not implemented; types are checked at runtime only where noted in the spec |
| Slices, `.to_str()`, arithmetic beyond `+`, multi-line strings | Not implemented |
| Benchmarks vs Python/LangChain | **Not done**; any efficiency claim is a hypothesis |
| Other runtimes (JS, Rust), IDE support, MCP interop | Planned |

## License

MIT (add a `LICENSE` file before publishing a release).
