import asyncio
import pathlib
import pytest

from axon import (AxonFailure, FailureKind, Interpreter, ParseError,
                  ToolRegistry, parse)
from axon.lexer import TK, tokenize

EXAMPLES = pathlib.Path(__file__).parent.parent / "examples"


async def _nosleep(_):  # keep retry tests instant
    return None


def run(src, registry=None, entry=None, inputs=None):
    interp = Interpreter(registry, sleep=_nosleep)
    return asyncio.run(interp.run(parse(src), entry, inputs))


def body(*lines, goal="t"):
    return "task T\n  goal: \"%s\"\n" % goal + "".join("  " + l + "\n" for l in lines)


def failing_then_ok(fail_times, kind=FailureKind.Timeout):
    """A tool whose op raises `fail_times` times, then returns 'ok'."""
    from axon.errors import Failure
    calls = {"n": 0}

    async def h(op, args):
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise AxonFailure(Failure.of(kind, "boom", "@flaky.go"))
        return "ok"
    reg = ToolRegistry()
    reg.register("flaky", h)
    return reg, calls


# ---------------------------------------------------------------- lexer ----
def test_lexer_comments_and_blank_lines_do_not_break_indent():
    toks = tokenize("task A\n  goal: \"x\"\n\n  # note\n  y <- 1  # trailing\n")
    kinds = [t.kind for t in toks]
    assert kinds.count(TK.INDENT) == 1 and kinds.count(TK.DEDENT) == 1


def test_lexer_continues_lines_inside_parens():
    toks = tokenize("task A\n  x <- @t.f(\n    1,\n    2\n  )\n")
    assert [t.kind for t in toks].count(TK.NEWLINE) == 2  # header + one statement


def test_lexer_rejects_bad_dedent_and_tabs_and_unclosed():
    with pytest.raises(IndentationError):
        tokenize("task A\n    x <- 1\n  y <- 2\n")
    with pytest.raises(IndentationError):
        tokenize("task A\n\tx <- 1\n")
    with pytest.raises(SyntaxError):
        tokenize("task A\n  x <- @t.f(1\n")


# --------------------------------------------------------------- parser ----
def test_parse_error_reports_line():
    with pytest.raises(ParseError) as ei:
        parse(body("emit 1"))
    assert ei.value.line == 3


def test_precedence_plus_binds_tighter_than_compare():
    r = run(body('x <- "a" + "b" == "ab"', "emit x as result"))
    assert r.result is True


def test_pipe_target_without_parens_and_comment_after_par():
    src = body("par  # concurrent", "  a <- 1", "  b <- 2", "emit a + b as result")
    assert run(src).result == 3


# ------------------------------------------------------------- examples ----
@pytest.mark.parametrize("name", ["research", "multi_agent", "memory"])
def test_examples_parse_and_run(name):
    src = (EXAMPLES / f"{name}.axon").read_text()
    r = run(src)
    assert r.result  # every example emits a non-empty result
    assert r.warnings == []


def test_memory_example_persists_via_side_effect():
    r = run((EXAMPLES / "memory.axon").read_text())
    assert any(e["task"] == "StoreInteraction" for e in r.effects)


def test_inputs_override_ctx_defaults():
    src = body('ctx_unused <- 1', "emit q as result").replace(
        '  goal: "t"\n', '  goal: "t"\n  ctx: q = "default"\n')
    assert run(src).result == "default"
    assert run(src, inputs={"q": "given"}).result == "given"


# ------------------------------------------------------------ semantics ----
def test_immutable_rebind_fails_but_mut_allows():
    with pytest.raises(AxonFailure) as ei:
        run(body("x <- 1", "x <- 2"))
    assert "immutable" in ei.value.failure.reason
    assert run(body("mut x <- 1", "x <- 2", "emit x as result")).result == 2


def test_nil_safe_access_and_nil_access_failure():
    ok = body("ctx_ok <- nil", "v <- ctx_ok?.a", "emit v as result")
    assert run(ok).result is None
    with pytest.raises(AxonFailure):
        run(body("n <- nil", "v <- n.a"))


def test_no_implicit_coercion():
    with pytest.raises(AxonFailure) as ei:
        run(body('x <- "a" + 1'))
    assert ei.value.failure.kind == FailureKind.BadOutput


def test_rank_sorts_descending_and_takes():
    src = body("fetch p <- @scholar.search(\"q\", top=7)",
               "rank p by citations take 2", "emit p as result")
    cites = [x["citations"] for x in run(src).result]
    assert len(cites) == 2 and cites == sorted(cites, reverse=True)


def test_pipe_maps_list_through_tool():
    src = body('items <- @web.search("q")', "out <- items >> @llm.score_relevance",
               "emit out.len as result")
    assert run(src).result == 5


def test_guard_raise_and_fallback():
    with pytest.raises(AxonFailure) as ei:
        run(body("x <- nil", 'guard x != nil else raise NotFound "need x"'))
    assert ei.value.failure.kind == FailureKind.NotFound
    assert run(body("x <- nil", 'guard x != nil else fallback("d")', "emit x as result")).result == "d"


def test_memo_caches_identical_calls_only():
    calls = []

    async def h(op, args):
        calls.append(dict(args))
        return len(calls)
    reg = ToolRegistry()
    reg.register("t", h)
    src = body("memo a <- @t.go(1)", "memo b <- @t.go(1)", "memo c <- @t.go(2)",
               "emit a + b + c as result")
    assert run(src, reg).result == 1 + 1 + 2 and len(calls) == 2


# ---------------------------------------------------------------- retry ----
def test_retry_recovers_after_transient_failures():
    reg, calls = failing_then_ok(0)
    # guard fails until the producer has been re-run: use a counter tool
    n = {"i": 0}

    async def h(op, args):
        n["i"] += 1
        return "good" if n["i"] >= 3 else None
    reg.register("c", h)
    src = body("fetch v <- @c.go()", "guard v != nil else retry(max=5)", "emit v as result")
    assert run(src, reg).result == "good" and n["i"] == 3


def test_retry_exhaustion_raises_typed_failure():
    async def h(op, args):
        return None
    reg = ToolRegistry()
    reg.register("c", h)
    src = body("fetch v <- @c.go()", "guard v != nil else retry(max=2)")
    with pytest.raises(AxonFailure) as ei:
        run(src, reg)
    f = ei.value.failure
    assert f.kind == FailureKind.BadOutput and f.context["attempts"] == 2


def test_retry_surfaces_unrecoverable_failure_immediately():
    reg, calls = failing_then_ok(99, kind=FailureKind.AuthError)
    # first call (before guard) must succeed for us to reach retry; wrap producer
    seq = iter([None])

    async def h(op, args):
        try:
            return next(seq)
        except StopIteration:
            from axon.errors import Failure
            raise AxonFailure(Failure.of(FailureKind.AuthError, "expired", "@c.go"))
    reg.register("c", h)
    with pytest.raises(AxonFailure) as ei:
        run(body("fetch v <- @c.go()", "guard v != nil else retry(max=3)"), reg)
    assert ei.value.failure.kind == FailureKind.AuthError


def test_retry_without_producer_is_an_error():
    with pytest.raises(AxonFailure):
        run(body("guard false else retry"))


# ------------------------------------------------------------------ par ----
def test_par_strict_propagates_first_failure():
    reg, _ = failing_then_ok(99)
    src = body("par", "  a <- 1", "  b <- @flaky.go()", "emit a as result")
    with pytest.raises(AxonFailure) as ei:
        run(src, reg)
    assert ei.value.failure.kind == FailureKind.Timeout


def test_par_tolerant_turns_failed_branch_into_nil():
    reg, _ = failing_then_ok(99)
    src = body("par tolerant", "  a <- 1", "  b <- @flaky.go()",
               "emit b as side_effect", "emit a as result")
    r = run(src, reg)
    assert r.result == 1 and r.effects[0]["value"] is None
    assert any(e["event"] == "par_branch_failed" for e in r.trace)


def test_par_branches_really_run_concurrently():
    import time

    async def slow(op, args):
        await asyncio.sleep(0.2)
        return 1
    reg = ToolRegistry()
    reg.register("s", slow)
    src = body("par", "  a <- @s.go()", "  b <- @s.go()", "  c <- @s.go()",
               "emit a + b + c as result")
    t0 = time.monotonic()
    assert run(src, reg).result == 3
    assert time.monotonic() - t0 < 0.5  # sequential would be ~0.6s


# ------------------------------------------------------ delegate / await ----
SUB = "\ntask Sub\n  goal: \"s\"\n  emit n + n as result\n"


def test_delegate_await_roundtrip():
    src = body("h <- delegate @a Sub(n=21)", "await h", "emit h as result") + SUB
    assert run(src).result == 42


def test_await_timeout_raises_timeout_failure():
    async def slow(op, args):
        await asyncio.sleep(1)
    reg = ToolRegistry()
    reg.register("remote", slow)  # delegate falls back to a registry agent
    src = body("h <- delegate @remote DoIt()", "await h timeout 50ms")
    with pytest.raises(AxonFailure) as ei:
        run(src, reg)
    assert ei.value.failure.kind == FailureKind.Timeout and ei.value.failure.recoverable


def test_unobserved_delegate_failure_is_reported_not_silent():
    src = body("delegate @a Bad()", "emit 1 as result") + \
        '\ntask Bad\n  goal: "b"\n  raise NotFound "nope"\n'
    r = run(src)
    assert r.result == 1 and r.warnings and "nope" in r.warnings[0]


def test_delegate_unknown_target_fails():
    with pytest.raises(AxonFailure) as ei:
        run(body("h <- delegate @ghost Missing()"))
    assert ei.value.failure.kind == FailureKind.NotFound
