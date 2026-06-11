# AXON — Agent eXecution and Orchestration Notation

A purpose-built language for AI agents. Token-dense, intent-first, and observable by default.

```axon
task ResearchAndDraft
  goal: "Summarize the 3 most-cited papers on diffusion models"
  ctx: user.prefs.style = "concise"

  fetch papers <- @scholar.search("diffusion models", top=10)
  rank papers by citations take 3

  par
    summary_1 <- @llm.summarize(papers[0])
    summary_2 <- @llm.summarize(papers[1])
    summary_3 <- @llm.summarize(papers[2])

  draft <- @llm.compose(summary_1, summary_2, summary_3)

  guard draft.word_count > 100 else retry(max=2)
  emit draft as result
```

## Why AXON?

| Language | Problem |
|----------|---------|
| Python | Too verbose for tokens; no native tool routing, memory, or typed failures |
| JSON/YAML | Not executable; requires a separate interpreter layer |
| SQL | Set-oriented, not action-oriented; wrong shape for multi-step agentic reasoning |
| **AXON** | One token per concept; intent readable by LLMs and humans; tool calls, memory, delegation, and failure are first-class |

## Design Principles

- **Token-dense** — Every token carries semantic weight. No brackets, semicolons, or boilerplate. Structure is implied by indentation and sigils.
- **Intent-first** — You declare *what* you want, not *how* to do it. The runtime resolves tool routing, retries, and parallelism.
- **Observable by default** — Every step emits a structured trace. Failures are typed, recoverable, and carry context forward.
- **Composable** — Tasks, tools, and agents are the same primitive. Any task can be handed off to a sub-agent with `@agent`.

## Quick Start

```axon
task HelloWorld
  goal: "Fetch the weather and greet the user"

  weather <- @web.fetch("https://wttr.in/?format=3")
  greeting <- @llm.compose("Say hello and mention: " + weather)
  emit greeting as result
```

## Repository Structure

```
axon/
├── spec/
│   ├── grammar.md          # Full language grammar (EBNF)
│   ├── types.md            # Type system specification
│   └── failures.md         # Typed failure catalogue
├── runtime/
│   ├── interpreter.py      # Reference interpreter
│   ├── lexer.py            # Tokenizer
│   └── tools.py            # Tool registry interface
├── examples/
│   ├── research.axon       # Research + summarization
│   ├── multi_agent.axon    # Delegation across agents
│   └── memory.axon         # memo + recall usage
└── README.md
```

## Language Reference

### Keywords

| Keyword | Purpose |
|---------|---------|
| `task` | Defines a named unit of work with `goal:` and `ctx:` |
| `fetch` | Retrieves data from a tool; assigns to binding |
| `rank` | Sorts a collection: `rank items by score take N` |
| `par` | Executes indented steps concurrently |
| `guard` | Inline assertion with `else retry/raise/fallback` |
| `emit` | Declares task output |
| `memo` | Caches a binding across task runs |
| `recall` | Reads from semantic memory; returns `nil` on miss |
| `delegate` | Hands subtask to another agent |
| `await` | Waits for a delegated result |
| `raise` | Typed failure with reason string |
| `retry` | Re-runs last fetch/delegate with failure context |

### Sigils

| Sigil | Meaning |
|-------|---------|
| `@tool` | Calls a registered tool or sub-agent |
| `<-` | Binding operator (immutable by default) |
| `>>` | Pipe: maps a collection through a tool |
| `?` | Nil-safe accessor |
| `#` | Inline trace annotation |

### Types

**Primitives:** `str` `int` `float` `bool` `nil`  
**Collections:** `list[T]` `map[K,V]`  
**Special:** `doc` (long text), `blob` (binary), `ref` (external resource pointer)

**Failure types:** `NotFound` `Timeout` `RateLimit` `AuthError` `BadOutput` `Ambiguous`  
Every failure carries `.reason: str`, `.step: str`, `.recoverable: bool`

## License

MIT
