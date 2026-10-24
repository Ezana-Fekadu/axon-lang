# AXON Type System

> **Note:** this document describes the intended type system. The reference interpreter enforces types only at runtime and only where `spec/grammar.md` ("Implemented semantics") says so. `doc`/`blob`/`ref` promotion and static inference are planned, not implemented.

AXON uses a minimal structural type system. Types are inferred from tool return signatures and literal values. Explicit annotations are optional.

## Primitive Types

| Type    | Description                          | Literal example       |
|---------|--------------------------------------|-----------------------|
| `str`   | UTF-8 string                         | `"hello"`             |
| `int`   | 64-bit integer                       | `42`                  |
| `float` | 64-bit IEEE 754 double               | `3.14`                |
| `bool`  | Boolean                              | `true` / `false`      |
| `nil`   | Absence of a value (not an error)    | `nil`                 |

## Collection Types

| Type       | Description                                  |
|------------|----------------------------------------------|
| `list[T]`  | Ordered sequence of elements of type T       |
| `map[K,V]` | Key-value store; keys are typically `str`    |

Collection operations:
- Index: `items[0]`, `items[-1]`
- Length: `items.len` (also on `str` and `map`); `str.word_count`
- Map through tool: `items >> @tool.op`

## Special Types

| Type   | Description |
|--------|-------------|
| `doc`  | Long-form text (>512 tokens). Stored by reference; LLM tools receive it chunked. |
| `blob` | Raw binary data (images, PDFs, audio). Passed to tools as a typed reference. |
| `ref`  | Pointer to an external resource (URL, file path, database row ID). Lazy — not fetched until used. |

## The Failure Type

Every tool call and `fetch` can produce a `Failure` instead of a value.

```
Failure {
  kind:        NotFound | Timeout | RateLimit | AuthError | BadOutput | Ambiguous
  reason:      str        # human-readable explanation
  step:        str        # which statement produced the failure
  recoverable: bool       # whether retry is likely to help
  context:     map[str, any]  # tool-specific metadata
}
```

Failures propagate upward unless caught by a `guard` statement. An uncaught `Failure` terminates the task and is emitted as the task's error output.

### Failure kinds

| Kind         | Meaning                                              | `recoverable` |
|--------------|------------------------------------------------------|---------------|
| `NotFound`   | Resource or result does not exist                    | false         |
| `Timeout`    | Tool did not respond within the deadline             | true          |
| `RateLimit`  | Tool refused due to quota; back off and retry        | true          |
| `AuthError`  | Credential missing or expired                        | false         |
| `BadOutput`  | Tool returned malformed or unexpected data           | sometimes     |
| `Ambiguous`  | Result is underspecified; agent needs clarification  | false         |

## Type Inference

Bindings inherit the return type of their right-hand expression:

```axon
fetch papers <- @scholar.search("query")   # papers: list[doc]
count <- papers.len                         # count: int
top <- papers[0]                           # top: doc
```

When a `par` block assigns to multiple bindings, each is typed independently.

## Nil Safety

The `?.` operator short-circuits to `nil` on absent fields rather than raising:

```axon
style <- user.prefs?.style    # str | nil
```

Guards can check for nil:

```axon
guard style != nil else fallback("concise")
```

## Type Coercion

AXON does not perform implicit coercion. `str + int` raises a `BadOutput` failure **at runtime** (there is no static checker yet). An explicit conversion helper is planned but not implemented.

## Structural Compatibility

Tool parameters are matched structurally. If `@llm.summarize` expects a `doc` and receives a `str`, the runtime auto-promotes `str` to `doc`. All other mismatches raise `BadOutput` at the call site.
