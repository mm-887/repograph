import harness  # noqa: F401  (must be first: neutralizes import-time side effects)
import unittest

from app.parser.extractor import extract_entities
from app.parser.python_parser import parser

MODULE_ID = "f.py:f.py:0"


def extract(source):
    tree = parser.parse(source.encode())
    entities, relationships = extract_entities(tree, "f.py")
    return entities, relationships


def names(entities):
    return {e["name"] for e in entities if e["type"] != "module"}


def of_type(relationships, kind):
    return [r for r in relationships if r["type"] == kind]


class NamingAndScopeTests(unittest.TestCase):
    CASES = [
        ("def f(): pass", {"f"}),
        ("class A:\n    def m(self): pass", {"A", "A.m"}),
        ("def outer():\n    def inner(): pass", {"outer", "outer.inner"}),
        ("class A:\n    def m(self):\n        def inner(): pass", {"A", "A.m", "A.m.inner"}),
        ("class A:\n    class In:\n        def m(self): pass", {"A", "A.In", "A.In.m"}),
        ("class A:\n    class In:\n        class Deep:\n            def m(self): pass", {"A", "A.In", "A.In.Deep", "A.In.Deep.m"}),
        ("@decorator\ndef f(): pass", {"f"}),
    ]

    def test_qualified_names(self):
        for source, expected in self.CASES:
            with self.subTest(source=source):
                entities, _ = extract(source)
                self.assertEqual(names(entities), expected)

    def test_defines_edges_come_from_the_direct_parent_scope(self):
        entities, rels = extract(
            "def top(): pass\n"
            "class A:\n"
            "    def m(self):\n"
            "        def inner(): pass\n"
            "    class In:\n"
            "        def n(self): pass\n"
        )
        ids = {e["name"]: e["id"] for e in entities}
        defines = {(r["from"], r["to"]) for r in of_type(rels, "defines")}
        self.assertEqual(defines, {
            (MODULE_ID, ids["top"]),
            (MODULE_ID, ids["A"]),
            (ids["A"], ids["A.m"]),
            (ids["A.m"], ids["A.m.inner"]),
            (ids["A"], ids["A.In"]),
            (ids["A.In"], ids["A.In.n"]),
        })

    def test_nested_function_has_no_class_define_edge(self):
        entities, rels = extract("class A:\n    def m(self):\n        def inner(): pass\n")
        ids = {e["name"]: e["id"] for e in entities}
        self.assertNotIn((ids["A"], ids["A.m.inner"]), {(r["from"], r["to"]) for r in of_type(rels, "defines")})

    def test_unnamed_definition_is_skipped(self):
        entities, _ = extract("def (x):\n    pass\n")
        self.assertEqual(names(entities), set())


class CallAttributionTests(unittest.TestCase):
    def test_calls_belong_to_the_innermost_scope(self):
        entities, rels = extract(
            "setup()\n"
            "def f():\n"
            "    one()\n"
            "    def g():\n"
            "        two()\n"
            "class C:\n"
            "    three()\n"
            "    def m(self): self.four()\n"
        )
        ids = {e["name"]: e["id"] for e in entities}
        calls = {(r["from"], r["to"]) for r in of_type(rels, "calls")}
        self.assertEqual(calls, {
            (MODULE_ID, "setup"),
            (ids["f"], "one"),
            (ids["f.g"], "two"),
            (ids["C"], "three"),
            (ids["C.m"], "self.four"),
        })

    def test_module_level_main_guard_call(self):
        _, rels = extract('def main(): pass\nif __name__ == "__main__":\n    main()\n')
        self.assertIn({"type": "calls", "from": MODULE_ID, "to": "main"}, rels)

    def test_call_target_text(self):
        table = [
            ("f()", "f"),
            ("a.b.c()", "a.b.c"),
            ("self.run()", "self.run"),
            ("super().save()", "super().save"),
            ("super(A, self).save()", "super().save"),
            ("make().run()", "<expr>.run"),
            ("items[0].run()", "<expr>.run"),
            ("f()()", "<expr>"),
        ]
        for source, expected in table:
            with self.subTest(source=source):
                _, rels = extract(f"def g():\n    {source}\n")
                targets = [r["to"] for r in of_type(rels, "calls")]
                self.assertIn(expected, targets)
                self.assertNotIn("make.run", targets)


class BaseClassTests(unittest.TestCase):
    def test_base_forms(self):
        table = [
            ("class A(Base): pass", ["Base"]),
            ("class A(mod.Base): pass", ["mod.Base"]),
            ("class A(Generic[T]): pass", ["Generic"]),
            ("class A(mod.Base[int], Other): pass", ["mod.Base", "Other"]),
            ("class A(Base, metaclass=ABCMeta): pass", ["Base"]),
            ("class A(metaclass=ABCMeta): pass", []),
            ("class A(make_base()): pass", []),
            ("class A: pass", []),
        ]
        for source, expected in table:
            with self.subTest(source=source):
                _, rels = extract(source)
                self.assertEqual([r["to"] for r in of_type(rels, "inherits")], expected)


class ImportRecordTests(unittest.TestCase):
    def records(self, source):
        _, rels = extract(source)
        return [(r["to"], r["level"], r["name"], r["alias"]) for r in of_type(rels, "imports")]

    def test_import_forms(self):
        table = [
            ("import a", [("a", 0, None, None)]),
            ("import a, b", [("a", 0, None, None), ("b", 0, None, None)]),
            ("import a.b as x", [("a.b", 0, None, "x")]),
            ("import a, b.c as y", [("a", 0, None, None), ("b.c", 0, None, "y")]),
            ("from m import x", [("m", 0, "x", None)]),
            ("from m import x, y as z", [("m", 0, "x", None), ("m", 0, "y", "z")]),
            ("from m import (x,\n    y)", [("m", 0, "x", None), ("m", 0, "y", None)]),
            ("from m import *", [("m", 0, "*", None)]),
            ("from . import x", [("", 1, "x", None)]),
            ("from .m import x", [("m", 1, "x", None)]),
            ("from ..p.q import y as z", [("p.q", 2, "y", "z")]),
        ]
        for source, expected in table:
            with self.subTest(source=source):
                self.assertEqual(self.records(source), expected)

    def test_imports_originate_from_the_module_entity(self):
        _, rels = extract("import a\nfrom b import c\n")
        self.assertEqual({r["from"] for r in of_type(rels, "imports")}, {MODULE_ID})

    def test_function_level_imports_are_attributed_to_the_module(self):
        _, rels = extract("def f():\n    import lazy\n")
        self.assertEqual([(r["from"], r["to"]) for r in of_type(rels, "imports")], [(MODULE_ID, "lazy")])


if __name__ == "__main__":
    unittest.main()
