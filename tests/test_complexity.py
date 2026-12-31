"""
No more tangled functions than there are (ADR-0099). Counted as ruff's C901
counts, without ruff, which the tests do not need: on 2026-12-31 the two agreed
on all 1,939 functions of the program.

The two ceilings come down when the code does, and do not go up. A function over
15 that is new is written in parts, or one that is there already is divided.
"""
import ast
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TANGLED = 15            # above it, ruff would say so
HOW_MANY = 26           # 25 on main; the branch of BWS-NG's components, reviewed first, has one more
THE_WORST = 35          # runner.py's _process


def ways(body):
    """How many more ways through these statements there are."""
    return sum(_of(node) for node in body)


def _of(node):
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return 1 + ways(node.body)
    if isinstance(node, ast.If | ast.For | ast.AsyncFor | ast.While):
        return 1 + ways(node.body) + ways(node.orelse)
    if isinstance(node, ast.Try | ast.TryStar):
        return (ways(node.body) + bool(node.orelse) + ways(node.orelse) + ways(node.finalbody)
                + sum(1 + ways(handler.body) for handler in node.handlers))
    if isinstance(node, ast.Match):
        return sum(1 + ways(case.body) for case in node.cases)
    return ways(node.body) if isinstance(node, ast.With | ast.AsyncWith | ast.ClassDef) else 0


def functions(source):
    """{(name, line): its complexity}"""
    return {(node.name, node.lineno): 1 + ways(node.body) for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)}


@pytest.mark.parametrize("body, count", [
    ("pass", 1), ("if a:\n  pass\n elif b:\n  pass\n else:\n  pass", 3),
    ("for a in b:\n  while c:\n   pass", 3), ("with a:\n  if b:\n   pass", 2),
    ("try:\n  pass\n except A:\n  pass\n except B:\n  pass\n else:\n  pass\n finally:\n  pass", 4),
    ("match a:\n  case 1:\n   pass\n  case _:\n   pass", 3), ("def g():\n  if a:\n   pass", 3),
    ("return [a for a in b if c and d]", 1)])
def test_it_counts_as_ruff_does(body, count):
    assert functions(f"def f():\n {body}")["f", 1] == count


def test_no_more_tangled_functions_than_there_are():
    tangled = []
    for folder in ("iemod_fetch", "iemod_fetch_gui"):
        for here, _dirs, names in os.walk(os.path.join(ROOT, folder)):
            for name in names:
                if name.endswith(".py"):
                    path = os.path.join(here, name)
                    with open(path, encoding="utf-8") as fh:
                        found = functions(fh.read())
                    tangled += [(count, f"{os.path.relpath(path, ROOT)}:{line} {function}")
                                for (function, line), count in found.items() if count > TANGLED]
    said = "\n".join(f"{count:3} {where}" for count, where in sorted(tangled, reverse=True))
    assert len(tangled) <= HOW_MANY and max(tangled)[0] <= THE_WORST, said
