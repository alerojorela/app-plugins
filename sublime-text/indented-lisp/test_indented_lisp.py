"""Roundtrip tests for indented_lisp.py.

Run standalone:  python3 test_indented_lisp.py
"""

import sys
import os

# Allow importing indented_lisp without Sublime Text
# by providing stub modules
class _StubModule:
    class TextCommand: pass
    def status_message(self, *a): pass
    def error_message(self, *a): pass

sys.modules.setdefault("sublime", _StubModule())
sys.modules.setdefault("sublime_plugin", _StubModule())

from indented_lisp import (
    tokenize, parse_lisp, render_indent, convert_to_parentheses, normalize,
    BracketList, Comment,
)


# ── helpers ──────────────────────────────────────────────────────────────────

def roundtrip_lisp(code):
    """lisp → indent → lisp  (normalized)"""
    ast, _ = parse_lisp(code)
    indented = render_indent(ast)
    back = convert_to_parentheses(indented)
    return normalize(back)


def roundtrip_indent(text):
    """indent → lisp → indent → lisp  (normalized)"""
    lisp1 = convert_to_parentheses(text)
    ast, _ = parse_lisp(lisp1)
    indented2 = render_indent(ast)
    lisp2 = convert_to_parentheses(indented2)
    return normalize(lisp1), normalize(lisp2)


# ── test cases ───────────────────────────────────────────────────────────────

# Cases that MUST roundtrip  (lisp → indent → lisp)
ROUNDTRIP_CASES = [
    # basic
    "(+ 1 2)",
    "(+ 1 2 3)",
    "(defun suma (a b) (+ a b))",
    "(write (suma 3 47))",
    "(defun suma (a b) (+ a b)) (write (suma 3 47))",

    # strings
    '(write "Hello, world!")',

    # nested
    "(if (> x 10) (print x) (print y))",
    "(pred1 a (b c) (pred2 d (pred3 e (print))))",

    # Racket brackets — multi-binding
    "(let ([x 1] [y 2]) (+ x y))",
    '(cond [(< 5 3) "Menor"] [(= 5 3) "Igual"] [else "Mayor"])',

    # deeply nested
    "(a (b (c (d e))))",

    # multiple top-level expressions
    "(define (f x) (+ x 1)) (f 5)",

    # atoms after sub-expression (each on own line)
    '(if (> x 10) "Menor" "Mayor")',

    # CL double-paren (· wrapper)
    "(let ((x 1) (y 2)) (+ x y))",
    '(let ((str "Hello, world!")) (string-upcase str))',

    # Racket wrapper paren around bracket (· wrapper)
    "(for/list ([i (in-range 5)]) (* i i))",
    '(let ([str "Hello, world!"]) (string-upcase str))',

    # quoted expressions (opaque tokens)
    "(write '(1 2 3))",
    "'(1 2 3)",
    "(write 'hello)",
    "(list '(1 (2 3) 4) 'x)",
]

# Cases that CANNOT roundtrip perfectly (documented limitations)
LOSSY_CASES = [
    # comments: preserved in indented form, stripped on reconversion
    ("(if (< 5 10) ; check\n    \"Menor\"\n    \"Mayor\")",
     "Comments stripped on reconversion"),

    # reader macros other than ' are separate atoms
    ("`(1 ,x 3)",
     "Backtick quasiquote not merged"),
]


# ── test runner ──────────────────────────────────────────────────────────────

def run_tests():
    passed = 0
    failed = 0

    print("=" * 60)
    print("ROUNDTRIP TESTS  (lisp \u2192 indent \u2192 lisp)")
    print("=" * 60)

    for code in ROUNDTRIP_CASES:
        expected = normalize(code)
        try:
            actual = roundtrip_lisp(code)
        except Exception as e:
            print(f"\n  FAIL  {code}")
            print(f"        EXCEPTION: {e}")
            failed += 1
            continue

        if actual == expected:
            print(f"  OK    {code}")
            passed += 1
        else:
            print(f"\n  FAIL  {code}")
            print(f"        expected: {expected}")
            print(f"        actual:   {actual}")

            # show intermediate indented form for debugging
            ast, _ = parse_lisp(code)
            indented = render_indent(ast)
            print(f"        indented:\n" +
                  "\n".join(f"          | {l}" for l in indented.splitlines()))
            failed += 1

    print()
    print("=" * 60)
    print("LOSSY CASES  (expected to differ, verify no crash)")
    print("=" * 60)

    for code, reason in LOSSY_CASES:
        try:
            result = roundtrip_lisp(code)
            original = normalize(code)
            status = "same" if result == original else "differs"
            print(f"  {status:7s} [{reason}] {code[:50]}...")
        except Exception as e:
            print(f"  ERROR  [{reason}] {e}")

    print()
    print("-" * 60)
    print(f"  {passed} passed, {failed} failed out of {passed + failed} roundtrip tests")
    print("-" * 60)
    return failed == 0


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
