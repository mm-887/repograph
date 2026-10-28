import harness  # noqa: F401
import unittest

from app.parser.extractor import extract_entities
from app.parser.metrics import count_loc
from app.parser.python_parser import parser


def extract(source):
    tree = parser.parse(source.encode())
    entities, relationships = extract_entities(tree, "f.py")
    return {e["name"] if e["type"] != "module" else "<module>": e for e in entities}


def metrics_of(source, name="<module>"):
    return extract(source)[name]["metrics"]


class ComplexityTests(unittest.TestCase):
    CASES = [
        ("def f(): pass", 1),
        ("def f(a):\n    if a: pass", 2),
        ("def f(a):\n    if a: pass\n    elif a > 1: pass\n    else: pass", 3),
        ("def f(a):\n    for i in a: pass", 2),
        ("def f(a):\n    async for i in a: pass", 2),
        ("def f(a):\n    while a: a -= 1", 2),
        ("def f(a):\n    for i in a:\n        while i: pass", 3),
        ("def f():\n    try: pass\n    except A: pass\n    except B: pass", 3),
        ("def f():\n    try: pass\n    except* A: pass", 2),
        ("def f():\n    try: pass\n    finally: pass", 1),
        ("def f(a, b, c):\n    return a and b or c", 3),
        ("def f(a, b, c, d):\n    return a and b and c and d", 4),
        ("def f(a):\n    return 1 if a else 2", 2),
        ("def f(a):\n    return [i for i in a]", 1),
        ("def f(a):\n    return [i for i in a if i]", 2),
        ("def f(a):\n    return [i for i in a if i if i > 1]", 3),
        ("def f(a):\n    return {k: v for k, v in a if v}", 2),
        ("def f(a):\n    return (i for i in a if i)", 2),
        ("def f(a):\n    match a:\n        case 1: pass\n        case 2: pass\n        case _: pass", 4),
        ("def f(a):\n    match a:\n        case x if x > 1: pass", 3),
        ("def f(a):\n    return lambda: 1 if a else 2", 2),
        ("def f(a):\n    with a: pass", 1),
        ("def f(a):\n    assert a", 1),
    ]

    def test_function_complexity_table(self):
        for source, expected in self.CASES:
            with self.subTest(source=source):
                self.assertEqual(metrics_of(source, "f")["complexity"], expected)

    def test_nested_function_is_excluded_from_its_parent(self):
        entities = extract(
            "def outer(a):\n"
            "    if a: pass\n"
            "    def inner(b):\n"
            "        if b: pass\n"
            "        for i in b: pass\n"
        )
        self.assertEqual(entities["outer"]["metrics"]["complexity"], 2)
        self.assertEqual(entities["outer.inner"]["metrics"]["complexity"], 3)

    def test_class_complexity_excludes_its_methods(self):
        entities = extract(
            "class A:\n"
            "    x = 1 if True else 2\n"
            "    def m(self, a):\n"
            "        if a: pass\n"
        )
        self.assertEqual(entities["A"]["metrics"]["complexity"], 2)
        self.assertEqual(entities["A.m"]["metrics"]["complexity"], 2)

    def test_module_level_code_counts_towards_the_module_only(self):
        entities = extract(
            "if True: pass\n"
            "def f(a):\n"
            "    if a: pass\n"
        )
        self.assertEqual(entities["<module>"]["metrics"]["complexity"], 2)
        self.assertEqual(entities["f"]["metrics"]["complexity"], 2)

    def test_decorators_and_defaults_do_not_change_the_definition_count(self):
        self.assertEqual(metrics_of("@deco\ndef f(a=1):\n    pass", "f")["complexity"], 1)


class TokenTests(unittest.TestCase):
    CASES = [
        ("def f(): pass", 6),
        ("def f(): pass  # trailing comment", 6),
        ("# only a comment\ndef f(): pass", 6),
        ("def f(x):\n    return x + 1", 10),
        ("def f():\n    x = 'abc'", 10),
        ("def f():\n    x = ''", 9),
        ("def f(x):\n    if x: return 1\n    return 2", 13),
    ]

    def test_function_token_table(self):
        for source, expected in self.CASES:
            with self.subTest(source=source):
                self.assertEqual(metrics_of(source, "f")["tokens"], expected)

    def test_module_tokens_exclude_comments(self):
        self.assertEqual(metrics_of("# c\nx = 1  # d\n")["tokens"], 3)

    def test_nested_tokens_count_for_the_parent(self):
        entities = extract("def outer():\n    def inner(): pass\n")
        self.assertEqual(entities["outer.inner"]["metrics"]["tokens"], 6)
        self.assertEqual(entities["outer"]["metrics"]["tokens"], 11)

    def test_empty_file(self):
        self.assertEqual(metrics_of(""), {"complexity": 1, "tokens": 0, "loc": 0, "total_complexity": 1, "max_complexity": 1, "imports": 0})


class LocTests(unittest.TestCase):
    def test_count_loc_ignores_blank_and_whitespace_only_lines(self):
        self.assertEqual(count_loc("a\n\n  \n\tb\n"), 2)
        self.assertEqual(count_loc(""), 0)
        self.assertEqual(count_loc("a\r\n\r\nb\r\n"), 2)

    def test_comment_lines_are_counted(self):
        self.assertEqual(metrics_of("def f():\n\n    # c\n    return 1\n", "f")["loc"], 3)

    def test_nested_lines_count_for_the_parent(self):
        entities = extract("def outer():\n    def inner():\n        pass\n")
        self.assertEqual(entities["outer"]["metrics"]["loc"], 3)
        self.assertEqual(entities["outer.inner"]["metrics"]["loc"], 2)


class ModuleTotalsTests(unittest.TestCase):
    SOURCE = (
        "import os\n"
        "from a import b, c\n"
        "\n"
        "def f(x):\n"
        "    if x: return 1\n"
        "    return 2\n"
        "\n"
        "def g():\n"
        "    pass\n"
    )

    def test_module_carries_file_totals(self):
        m = metrics_of(self.SOURCE)
        self.assertEqual(m["complexity"], 1)
        self.assertEqual(m["total_complexity"], 1 + 2 + 1)
        self.assertEqual(m["max_complexity"], 2)
        self.assertEqual(m["imports"], 3)
        self.assertEqual(m["loc"], 7)

    def test_only_the_module_has_totals(self):
        entities = extract(self.SOURCE)
        self.assertEqual(set(entities["f"]["metrics"]), {"complexity", "tokens", "loc"})
        self.assertEqual(set(entities["<module>"]["metrics"]), {"complexity", "tokens", "loc", "total_complexity", "max_complexity", "imports"})

    def test_every_entity_has_scalar_metrics(self):
        for entity in extract("class A:\n    def m(self): pass\ndef f(): pass\n").values():
            self.assertTrue(all(isinstance(v, int) for v in entity["metrics"].values()))

    def test_star_and_relative_imports_are_counted(self):
        self.assertEqual(metrics_of("from . import a\nfrom .b import *\nimport x as y\n")["imports"], 3)

    def test_invalid_syntax_still_yields_metrics(self):
        entities = extract("def f(:\n    pass\nx = = 1\n")
        self.assertIn("metrics", entities["<module>"])


if __name__ == "__main__":
    unittest.main()
