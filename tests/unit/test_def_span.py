"""A smell of a signature spans the ``def`` statement, not the body: the
function is not long or tangled because of how its parameters are declared."""

from __future__ import annotations

import ast
import textwrap

from moses.commandments._ast_helpers import def_span, statement_lines
from moses.models import SourceFile


def _spans(source: str) -> list[tuple[int, int]]:
    tree = ast.parse(textwrap.dedent(source).lstrip("\n"))
    return [def_span(node) for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


def test_the_span_runs_from_the_def_line_to_the_end_of_the_signature():
    source = """
        @decorated
        def wrapped(
            a,
            b,
        ) -> int:
            return a + b

        async def short(a): return a

        def documented(a):
            \"\"\"Doc.\"\"\"
            return a
    """
    assert _spans(source) == [(2, 5), (8, 8), (10, 10)]


def test_the_span_touches_the_def_statement_and_no_other(tmp_path):
    text = "def f(\n    a,\n    b,\n):\n    x = a\n    return x + b\n"
    source = SourceFile(path=tmp_path / "a.py", relpath="a.py", text=text)
    first, last = _spans(text)[0]
    touched = [span for span in statement_lines(source) if span[0] <= last and first <= span[1]]
    assert touched == [(1, 4)]
