"""Command line: python -m axon FILE [--task NAME] [--input k=v ...] [--trace] [--check]"""
from __future__ import annotations
import argparse
import asyncio
import json
import sys

from .errors import AxonFailure
from .interpreter import Interpreter
from .parser import ParseError, parse


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="axon", description="Run an AXON program (stub tools by default).")
    ap.add_argument("file")
    ap.add_argument("--task", help="entry task (default: first in file)")
    ap.add_argument("--input", "-i", action="append", default=[], metavar="K=V",
                    help="string input bound in the entry task (repeatable)")
    ap.add_argument("--trace", action="store_true", help="print the structured trace as JSON lines to stderr")
    ap.add_argument("--check", action="store_true", help="parse only; do not run")
    ns = ap.parse_args(argv)

    try:
        with open(ns.file, encoding="utf-8") as fh:
            program = parse(fh.read())
    except (OSError, SyntaxError) as e:
        print(f"axon: {e}", file=sys.stderr)
        return 2
    if ns.check:
        print(f"ok: {len(program.tasks)} task(s): " + ", ".join(t.name for t in program.tasks))
        return 0

    inputs = {}
    for kv in ns.input:
        if "=" not in kv:
            print(f"axon: --input expects K=V, got {kv!r}", file=sys.stderr)
            return 2
        k, v = kv.split("=", 1)
        inputs[k] = v

    try:
        res = asyncio.run(Interpreter(trace=ns.trace).run(program, ns.task, inputs))
    except AxonFailure as e:
        print(f"axon: FAILED {e.failure}", file=sys.stderr)
        return 1
    if ns.trace:
        for ev in res.trace:
            print(json.dumps(ev), file=sys.stderr)
    for w in res.warnings:
        print(f"axon: warning: {w}", file=sys.stderr)
    out = res.result if isinstance(res.result, str) else json.dumps(res.result, indent=2, default=repr)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
