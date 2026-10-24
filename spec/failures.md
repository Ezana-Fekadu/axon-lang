# AXON Typed Failure Catalogue

Every failure in AXON is structured, typed, and carries enough context for a parent task or orchestrator to decide what to do next.

## Failure Anatomy

```
Failure {
  kind:        FailureKind   # enum — see below
  reason:      str           # human-readable, suitable for LLM consumption
  step:        str           # AXON statement that raised (e.g. "fetch papers")
  recoverable: bool          # hint to retry logic
  context:     map[str,any]  # tool-specific fields (headers, codes, partial results)
}
```

## Failure Kinds

### `NotFound`
The requested resource, result, or entity does not exist.

```axon
fetch user <- @db.get("users", id=99999)
# raises: NotFound "no user with id 99999" at step "fetch user"
```

**recoverable:** `false` — retrying the same query will produce the same result.  
**typical context fields:** `{ "resource": "users", "key": 99999 }`

---

### `Timeout`
The tool did not respond within the allowed window.

```axon
fetch result <- @web.fetch("https://slow-api.example.com")
# raises: Timeout "no response after 30s" at step "fetch result"
```

**recoverable:** `true` — the service may respond on a subsequent attempt.  
**typical context fields:** `{ "deadline_ms": 30000, "elapsed_ms": 30001, "url": "..." }`

---

### `RateLimit`
The tool refused the request due to quota exhaustion.

```axon
fetch data <- @openai.embed(doc)
# raises: RateLimit "429 Too Many Requests; retry after 60s" at step "fetch data"
```

**recoverable:** `true` — wait for `context.retry_after_ms` then retry.  
**typical context fields:** `{ "retry_after_ms": 60000, "quota": "tokens_per_min", "limit": 90000 }`

*Planned:* `retry(backoff=exp)` will honour `retry_after_ms` when present. Today the backoff schedule is fixed by the `delay`/`backoff` options.

---

### `AuthError`
A credential is missing, expired, or lacks the required scope.

```axon
fetch inbox <- @gmail.list_messages(unread=true)
# raises: AuthError "token expired" at step "fetch inbox"
```

**recoverable:** `false` — the agent cannot resolve auth issues autonomously. The failure is escalated to the orchestrator for human-in-the-loop resolution.  
**typical context fields:** `{ "scope_required": "gmail.readonly", "token_status": "expired" }`

---

### `BadOutput`
The tool returned a value that does not match its declared schema, or that is malformed, truncated, or semantically nonsensical.

```axon
fetch summary <- @llm.summarize(doc)
# raises: BadOutput "output is empty string" at step "fetch summary"
```

**recoverable:** sometimes — for LLM tools, `recoverable: true` with a re-prompt. For data tools, usually `false`.  
**typical context fields:** `{ "expected_type": "str", "received": "", "tool": "@llm.summarize" }`

---

### `Ambiguous`
The result is underspecified or the agent needs external clarification to proceed safely. This failure is never auto-retried — it is always escalated.

```axon
fetch target <- @db.find("users", name="John Smith")
# raises: Ambiguous "3 users match; clarification required" at step "fetch target"
```

**recoverable:** `false` — retrying the same query is not useful. Resolution requires human input or additional context.  
**typical context fields:** `{ "matches": 3, "candidates": [...] }`

## Guard Patterns

### Retry with exponential backoff
```axon
fetch data <- @api.get(endpoint)
guard data != nil else retry(max=3, backoff=exp, delay=1s)
```

### Fallback to a cheaper tool
```axon
fetch answer <- @expensive_model.answer(q)
guard answer != nil else fallback(@fast_model.answer(q))
```

### Escalate immediately
```axon
fetch creds <- @vault.get("prod_key")
guard creds != nil else raise AuthError "vault unreachable; cannot proceed"
```

### Tolerant parallel — partial results OK
```axon
par tolerant
  r1 <- @source_a.fetch(q)
  r2 <- @source_b.fetch(q)
# r1/r2 are nil on individual failure
guard r1 != nil else fallback(r2)
guard r1 != nil else raise NotFound "all sources failed"
```

## Failure Propagation

1. A tool call, `await`, `raise`, or runtime check raises a `Failure`.
2. A `guard` does **not** catch tool failures; it only checks a condition and then retries, raises, or falls back.
3. Inside `par tolerant`, a failing branch is converted to `nil` and recorded in the trace.
4. Otherwise the failure propagates up the call chain, through `await` for delegated tasks.
5. An uncaught failure at the top level terminates the run; `.step` (task:line) and `.context` are preserved.
6. Delegated tasks that nobody awaits cannot propagate; their failures are reported as warnings.
