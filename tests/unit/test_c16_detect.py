"""#16 flags a block of logic that exists twice: every later change has to be
made in both places, and the copy that is missed becomes a bug."""

from __future__ import annotations

import textwrap

from moses.commandments.c16_dry import DRY

ORIGINAL = """
def total_price(orders, rate):
    total = 0
    for order in orders:
        if order.status == "open":
            total += order.amount * rate
        else:
            total -= order.refund
    return round(total, 2)
"""

# The same logic after a copy-and-adapt edit: new names, new literals, type
# hints and a docstring.
ADAPTED = '''
def sum_invoices(invoices: list, factor: float) -> float:
    """Sum the invoices."""
    result = 0
    for invoice in invoices:
        if invoice.status == "unpaid":
            result += invoice.amount * factor
        else:
            result -= invoice.refund
    return round(result, 4)
'''


def _found(make_codebase, files, **overrides):
    files = {path: textwrap.dedent(text).lstrip("\n") for path, text in files.items()}
    return DRY().detect(make_codebase(files), DRY.RuleConfig(**overrides))


def test_a_copied_and_adapted_block_is_flagged_in_both_places(make_codebase):
    found = _found(make_codebase, {"a.py": ORIGINAL, "b.py": ADAPTED}, min_clone_nodes=20)
    assert [(v.file, v.symbol, v.reason, v.line, v.end_line) for v in found] == [
        ("a.py", "total_price", "clone", 2, 8),
        ("b.py", "sum_invoices", "clone", 3, 9),
    ]
    assert found[0].detail["also_at"] == "b.py:3"
    assert found[1].detail["also_at"] == "a.py:2"


def test_a_different_attribute_or_called_function_is_different_code(make_codebase):
    renamed = ORIGINAL.replace("total_price", "other")
    assert len(_found(make_codebase, {"a.py": ORIGINAL, "b.py": renamed}, min_clone_nodes=25)) == 2
    other_attribute = renamed.replace("order.refund", "order.penalty")
    other_call = renamed.replace("round(", "ceil(")
    for changed in (other_attribute, other_call):
        files = {"a.py": ORIGINAL, "b.py": changed}
        assert _found(make_codebase, files, min_clone_nodes=25) == [], changed


def test_a_block_smaller_than_the_minimum_is_not_a_clone(make_codebase):
    files = {"a.py": ORIGINAL, "b.py": ADAPTED}
    assert _found(make_codebase, files, min_clone_nodes=200) == []


def test_two_copies_in_one_function_are_found_and_overlap_is_not_a_copy(make_codebase):
    twice = """
        def check(a, b):
            major, minor = a.split(".")[:2]
            major, minor = int(major), int(minor)
            assert (2, 0) <= (major, minor) < (4, 0)

            major, minor = b.split(".")[:2]
            major, minor = int(major), int(minor)
            assert (3, 0) <= (major, minor) < (8, 0)
    """
    found = _found(make_codebase, {"a.py": twice}, min_clone_nodes=25)
    assert [(v.line, v.end_line) for v in found] == [(2, 4), (6, 8)]
    once = {"a.py": ORIGINAL}
    assert _found(make_codebase, once, min_clone_nodes=10) == []


def test_a_run_of_one_repeated_simple_statement_is_not_a_clone(make_codebase):
    # Ten add_argument calls are a list written as code, not duplicated logic.
    arguments = "\n".join(f'    parser.add_argument("--opt{i}", default={i})' for i in range(10))
    source = f"def build(parser):\n{arguments}\n    return parser\n"
    assert _found(make_codebase, {"a.py": source}, min_clone_nodes=20) == []


def test_declarations_at_module_and_class_level_are_not_searched(make_codebase):
    table = "\n".join(f'NAME_{i} = compute("{i}", {i})' for i in range(12)) + "\n"
    assert _found(make_codebase, {"a.py": table, "b.py": table}, min_clone_nodes=20) == []


def test_a_long_duplicate_is_one_violation_per_copy(make_codebase):
    body = "\n".join(
        f"    if x.f{i}:\n        y.g{i}(x.h{i} + {i})" for i in range(12)
    )
    files = {"a.py": f"def one(x, y):\n{body}\n", "b.py": f"def two(p, q):\n{body}\n"}
    found = _found(make_codebase, files, min_clone_nodes=20)
    assert [(v.file, v.line, v.end_line) for v in found] == [("a.py", 2, 25), ("b.py", 2, 25)]


def test_no_parsable_file_is_not_measured(make_codebase):
    assert _found(make_codebase, {"a.py": "def broken(:\n"}) is None
    assert _found(make_codebase, {"a.py": "X = 1\n"}) == []


def test_tables_of_literals_are_data_not_duplicated_logic(make_codebase):
    colours = "def colours():\n    return {" + ", ".join(f'"c{i}": ({i}, 0, 0)' for i in range(8)) + "}\n"
    sizes = "def sizes():\n    return {" + ", ".join(f'"s{i}": (0, {i}, 9)' for i in range(8)) + "}\n"
    numbers = "def numbers():\n    return [" + ", ".join(str(i) for i in range(40)) + "]\n"
    letters = "def letters():\n    return [" + ", ".join(f'"{i}"' for i in range(40)) + "]\n"
    files = {"a.py": colours + numbers, "b.py": sizes + letters}
    assert _found(make_codebase, files, min_clone_nodes=20) == []


def test_adjacent_copies_point_at_a_copy_outside_themselves_when_there_is_one(make_codebase):
    block = "    major, minor = v.split('.')[:2]\n    major, minor = int(major), int(minor)\n    check((2, 0) <= (major, minor))\n"
    files = {"a.py": "def thrice(v):\n" + block * 3, "b.py": "def once(v):\n" + block}
    found = _found(make_codebase, files, min_clone_nodes=25)
    assert [(v.file, v.line, v.end_line) for v in found] == [("a.py", 2, 10), ("b.py", 2, 4)]
    assert found[0].detail["also_at"] == "b.py:2"


def test_an_expression_too_deep_to_walk_does_not_stop_the_rule(make_codebase):
    deep = "def deep(a):\n    x = " + "+".join(["a"] * 3000) + "\n    return x\n"
    found = _found(make_codebase, {"a.py": ORIGINAL + deep, "b.py": ADAPTED}, min_clone_nodes=20)
    assert [v.symbol for v in found] == ["total_price", "sum_invoices"]


def test_a_long_elif_chain_is_walked_once(make_codebase):
    arms = "".join(f"    elif x == {i}:\n        y = f{i}(x)\n" for i in range(600))
    source = "def pick(x):\n    if x is None:\n        y = 0\n" + arms + "    return y\n"
    import time
    start = time.perf_counter()
    assert _found(make_codebase, {"a.py": source}, min_clone_nodes=20) == []
    assert time.perf_counter() - start < 2.0


def test_match_captures_are_names_like_any_other(make_codebase):
    template = """
        def {name}(command):
            match command:
                case [{a}, {b}]:
                    return {a}.strip() + {b}.strip()
                case _:
                    return str(command).strip().lower().title()
    """
    files = {
        "a.py": template.format(name="one", a="left", b="right"),
        "b.py": template.format(name="two", a="first", b="second"),
    }
    assert len(_found(make_codebase, files, min_clone_nodes=20)) == 2
