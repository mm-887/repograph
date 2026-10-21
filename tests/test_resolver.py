import harness
from unittest import mock

import networkx.classes.reportviews as reportviews

from app.graph.store import RepoGraph
from app.parser.pipeline import build_graph


def label(graph, node_id):
    data = graph.G.nodes[node_id]
    if data.get("type") == "module":
        parts = data["file"].replace("\\", "/").split("/")
        return "/".join(parts[-2:]) if parts[-1] == "__init__.py" else parts[-1]
    return data.get("name", node_id)


class ResolverTestCase(harness.IsolatedTestCase):
    def build(self, files):
        self.write_repo("o", "r", files)
        graph, _, report = build_graph("o", "r")
        self.assertEqual(report["skipped"], [])
        return graph

    def edges(self, graph, kind):
        return {
            (label(graph, u), label(graph, v))
            for u, v, d in graph.G.edges(data=True)
            if kind in d.get("kinds", [d.get("type")])
        }

    def calls(self, graph):
        return self.edges(graph, "calls")


class ReceiverResolutionTests(ResolverTestCase):
    def test_self_and_cls_resolve_within_the_class_and_its_bases(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    def helper(self): pass\n"
            "    def run(self): self.helper()\n"
            "    @classmethod\n"
            "    def make(cls): return cls.build()\n"
            "    @classmethod\n"
            "    def build(cls): pass\n"
            "class B(A):\n"
            "    def go(self): self.helper()\n"
        )})
        self.assertEqual(self.calls(g), {("A.run", "A.helper"), ("A.make", "A.build"), ("B.go", "A.helper")})

    def test_subclass_override_wins_over_base(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    def h(self): pass\n"
            "class B(A):\n"
            "    def h(self): pass\n"
            "    def go(self): self.h()\n"
        )})
        self.assertEqual(self.calls(g), {("B.go", "B.h")})

    def test_self_call_from_nested_function_uses_enclosing_class(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    def h(self): pass\n"
            "    def m(self):\n"
            "        def inner(): self.h()\n"
            "        inner()\n"
        )})
        self.assertEqual(self.calls(g), {("A.m.inner", "A.h"), ("A.m", "A.m.inner")})

    def test_super_resolves_to_base_method_without_self_loop(self):
        g = self.build({"a.py": (
            "class Base:\n"
            "    def save(self): pass\n"
            "class Child(Base):\n"
            "    def save(self): super().save()\n"
            "class Grand(Child):\n"
            "    def save(self): super(Grand, self).save()\n"
        )})
        self.assertEqual(self.calls(g), {("Child.save", "Base.save"), ("Grand.save", "Child.save")})

    def test_super_with_external_base_creates_no_edge(self):
        g = self.build({"a.py": (
            "from django.db import models\n"
            "class Model(models.Model):\n"
            "    def save(self): super().save()\n"
            "class Other:\n"
            "    def save(self): pass\n"
        )})
        self.assertEqual(self.calls(g), set())

    def test_super_through_diamond_follows_mro(self):
        g = self.build({"a.py": (
            "class Base:\n"
            "    def go(self): pass\n"
            "class L(Base):\n"
            "    def go(self): super().go()\n"
            "class R(Base):\n"
            "    def go(self): super().go()\n"
            "class D(L, R):\n"
            "    def go(self): super().go()\n"
        )})
        self.assertEqual(self.calls(g), {("L.go", "Base.go"), ("R.go", "Base.go"), ("D.go", "L.go")})

    def test_external_receiver_does_not_bind_to_unrelated_method(self):
        g = self.build({"a.py": (
            "import requests\n"
            "class Client:\n"
            "    def get(self, url): pass\n"
            "def fetch(): return requests.get('u')\n"
        )})
        self.assertEqual(self.calls(g), set())
        self.assertEqual(g.G.nodes["requests"]["type"], "external_module")

    def test_unknown_receivers_are_dropped(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    def run(self): pass\n"
            "def f(obj):\n"
            "    obj.run()\n"
            "    A().run()\n"
            "    make().run()\n"
            "class B:\n"
            "    def m(self): self.attr.run()\n"
        )})
        self.assertEqual(self.calls(g), {("f", "A")})  # only the constructor call

    def test_duplicate_method_names_are_not_guessed(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    def run(self): pass\n"
            "    def x(self): self.run()\n"
            "class B:\n"
            "    def run(self): pass\n"
            "def f(thing): thing.run()\n"
        )})
        self.assertEqual(self.calls(g), {("A.x", "A.run")})

    def test_class_attribute_access_resolves_through_the_class(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    @staticmethod\n"
            "    def make(): pass\n"
            "class B(A): pass\n"
            "def f():\n"
            "    A.make()\n"
            "    B.make()\n"
        )})
        self.assertEqual(self.calls(g), {("f", "A.make")})


class NameResolutionTests(ResolverTestCase):
    def test_same_file_name_wins_over_other_files(self):
        g = self.build({
            "a.py": "def dup(): pass\ndef caller(): dup()\n",
            "b.py": "def dup(): pass\n",
        })
        self.assertEqual(self.calls(g), {("caller", "dup")})
        (target,) = [v for u, v, d in g.G.edges(data=True) if d["type"] == "calls"]
        self.assertTrue(g.G.nodes[target]["file"].endswith("a.py"))

    def test_ambiguous_bare_name_without_import_is_dropped(self):
        g = self.build({
            "a.py": "def dup(): pass\n",
            "b.py": "def dup(): pass\n",
            "c.py": "def caller(): dup()\n",
        })
        self.assertEqual(self.calls(g), set())

    def test_unique_bare_name_without_import_is_not_guessed_across_files(self):
        g = self.build({"a.py": "def only(): pass\n", "c.py": "def caller(): only()\n"})
        self.assertEqual(self.calls(g), set())

    def test_nested_function_called_from_its_parent(self):
        g = self.build({"a.py": "def outer():\n    def inner(): pass\n    inner()\n"})
        self.assertEqual(self.calls(g), {("outer", "outer.inner")})
        self.assertEqual(self.edges(g, "defines"), {("a.py", "outer"), ("outer", "outer.inner")})

    def test_nested_names_and_defines_parents(self):
        g = self.build({"a.py": (
            "class A:\n"
            "    def m(self):\n"
            "        def inner(): pass\n"
            "    class In:\n"
            "        def n(self): pass\n"
        )})
        self.assertEqual(self.edges(g, "defines"), {
            ("a.py", "A"), ("A", "A.m"), ("A.m", "A.m.inner"), ("A", "A.In"), ("A.In", "A.In.n"),
        })

    def test_module_level_call_belongs_to_the_module(self):
        g = self.build({"a.py": 'def main(): pass\nif __name__ == "__main__":\n    main()\n'})
        self.assertEqual(self.calls(g), {("a.py", "main")})

    def test_recursion_is_kept(self):
        g = self.build({"a.py": "def f(n):\n    return f(n - 1)\n"})
        self.assertEqual(self.calls(g), {("f", "f")})

    def test_constructor_call_points_at_the_class(self):
        g = self.build({"a.py": "class A: pass\ndef f(): return A()\n"})
        self.assertEqual(self.calls(g), {("f", "A")})

    def test_calls_inside_class_body(self):
        g = self.build({"a.py": "def make(): pass\nclass A:\n    x = make()\n"})
        self.assertEqual(self.calls(g), {("A", "make")})

    def test_builtin_shadowing_only_applies_to_the_defining_module(self):
        g = self.build({"a.py": "def print(): pass\n", "b.py": "def f(): print()\n"})
        self.assertEqual(self.calls(g), set())


class ImportResolutionTests(ResolverTestCase):
    PKG = {
        "pkg/__init__.py": "",
        "pkg/mod.py": "def f(): pass\nclass K:\n    def m(self): pass\n",
    }

    def with_pkg(self, **extra):
        return self.build({**self.PKG, **extra})

    def test_import_forms_resolve_calls(self):
        g = self.with_pkg(**{"main.py": (
            "import pkg.mod as m\n"
            "from pkg import mod as mm\n"
            "from pkg.mod import f as g\n"
            "import pkg.mod\n"
            "def use1(): m.f()\n"
            "def use2(): mm.f()\n"
            "def use3(): g()\n"
            "def use4(): pkg.mod.f()\n"
            "def use5(): m.K.m(None)\n"
        )})
        self.assertEqual(self.calls(g), {("use1", "f"), ("use2", "f"), ("use3", "f"), ("use4", "f"), ("use5", "K.m")})

    def test_reexport_through_package_init(self):
        g = self.build({
            "pkg/__init__.py": "from .mod import f\n",
            "pkg/mod.py": "def f(): pass\n",
            "main.py": "from pkg import f\ndef use(): f()\n",
        })
        self.assertEqual(self.calls(g), {("use", "f")})

    def test_relative_imports(self):
        g = self.build({
            "pkg/__init__.py": "",
            "pkg/b.py": "def g(): pass\n",
            "pkg/a.py": "from .b import g\nfrom . import b\ndef one(): g()\ndef two(): b.g()\n",
            "pkg/sub/__init__.py": "",
            "pkg/sub/c.py": "from ..b import g as gg\nfrom .. import b as bb\ndef three(): gg()\ndef four(): bb.g()\n",
        })
        self.assertEqual(self.calls(g), {("one", "g"), ("two", "g"), ("three", "g"), ("four", "g")})
        imports = self.edges(g, "imports")
        self.assertLessEqual({("a.py", "b.py"), ("c.py", "b.py"), ("a.py", "g"), ("c.py", "g")}, imports)

    def test_function_level_import_binds_for_the_module(self):
        g = self.with_pkg(**{"main.py": "def use():\n    from pkg.mod import f\n    f()\n"})
        self.assertEqual(self.calls(g), {("use", "f")})
        self.assertIn(("main.py", "f"), self.edges(g, "imports"))

    def test_star_import(self):
        g = self.with_pkg(**{"main.py": "from pkg.mod import *\ndef use(): f()\n"})
        self.assertEqual(self.calls(g), {("use", "f")})

    def test_src_layout_package_is_importable_by_package_name(self):
        g = self.build({
            "src/pkg/__init__.py": "",
            "src/pkg/mod.py": "def f(): pass\n",
            "tests/use.py": "from pkg.mod import f\ndef t(): f()\n",
        })
        self.assertEqual(self.calls(g), {("t", "f")})

    def test_internal_import_edges_start_at_the_module_entity(self):
        g = self.with_pkg(**{"main.py": "import pkg.mod\nfrom pkg.mod import f, K\nfrom pkg import mod\n"})
        imports = self.edges(g, "imports")
        self.assertIn(("main.py", "mod.py"), {(s, t.split("/")[-1]) for s, t in imports})
        self.assertIn(("main.py", "f"), imports)
        self.assertIn(("main.py", "K"), imports)
        for u, v, d in g.G.edges(data=True):
            if d["type"] == "imports":
                self.assertEqual(g.G.nodes[u]["type"], "module")
                self.assertIn("file", g.G.nodes[u])  # a real module entity, never a path-only placeholder

    def test_import_edge_records_imported_names(self):
        g = self.with_pkg(**{"main.py": "from pkg.mod import f, K\n"})
        by_target = {label(g, v): d["names"] for u, v, d in g.G.edges(data=True) if d["type"] == "imports"}
        self.assertEqual(by_target, {"f": ["f"], "K": ["K"]})

    def test_external_imports_are_named_by_module_not_by_statement_text(self):
        g = self.build({"a.py": (
            "import os, sys as s\n"
            "import numpy.linalg as la\n"
            "from . import missing\n"
            "from ..nowhere import thing\n"
            "from collections import OrderedDict\n"
        )})
        externals = {n for n, d in g.G.nodes(data=True) if d.get("type") == "external_module"}
        self.assertEqual(externals, {"os", "sys", "numpy.linalg", "collections"})
        for n in externals:
            self.assertEqual(g.G.nodes[n]["name"], n)
        self.assertFalse([n for n in g.G.nodes if n in (".", "sys as s", "")])

    def test_no_path_only_module_nodes(self):
        g = self.with_pkg(**{"main.py": "import os\nimport pkg.mod\n"})
        for node_id, data in g.G.nodes(data=True):
            if data.get("type") == "module":
                self.assertIn("file", data)
                self.assertIn("code", data)

    def test_imported_name_shadowing_prefers_local_definition(self):
        g = self.with_pkg(**{"main.py": "from pkg.mod import f\ndef f(): pass\ndef use(): f()\n"})
        (target,) = [v for u, v, d in g.G.edges(data=True) if "calls" in d["kinds"]]
        self.assertTrue(g.G.nodes[target]["file"].endswith("main.py"))

    def test_import_cycles_terminate(self):
        g = self.build({
            "pkg/__init__.py": "",
            "pkg/a.py": "from .b import *\nfrom .b import y\ndef x(): pass\n",
            "pkg/b.py": "from .a import *\nfrom .a import x\ndef y(): pass\ndef use(): x()\n",
        })
        self.assertEqual(self.calls(g), {("use", "x")})


class InheritanceResolutionTests(ResolverTestCase):
    def test_base_class_forms(self):
        g = self.build({
            "base.py": "class Base: pass\nclass Mixin: pass\n",
            "a.py": (
                "import base\n"
                "import base as b2\n"
                "from base import Mixin as M\n"
                "from typing import Generic, TypeVar\n"
                "from abc import ABCMeta\n"
                "class One(base.Base): pass\n"
                "class Two(b2.Base, M): pass\n"
                "class Three(Generic[T], metaclass=ABCMeta): pass\n"
                "class Four(One): pass\n"
                "class Five(base.Base[int]): pass\n"
            ),
        })
        self.assertEqual(self.edges(g, "inherits"), {
            ("One", "Base"), ("Two", "Base"), ("Two", "Mixin"), ("Four", "One"), ("Five", "Base"),
        })

    def test_inheritance_from_nested_and_shadowed_names(self):
        g = self.build({"a.py": (
            "class Outer:\n"
            "    class Inner: pass\n"
            "    class Sub(Inner): pass\n"
            "class Base: pass\n"
            "class Cls(Base): pass\n"
        )})
        self.assertEqual(self.edges(g, "inherits"), {("Outer.Sub", "Outer.Inner"), ("Cls", "Base")})

    def test_cyclic_inheritance_does_not_hang(self):
        g = self.build({"a.py": "class A(B): pass\nclass B(A):\n    def m(self): self.m()\n"})
        self.assertIn(("B.m", "B.m"), self.calls(g))


class EfficiencyTests(ResolverTestCase):
    def count_node_scans(self, file_count):
        files = {
            f"m{i}.py": "".join(f"def f{j}():\n    f{(j + 1) % 5}()\n    ext.go()\n    self.nothing()\n" for j in range(5))
            for i in range(file_count)
        }
        counts = {"call": 0, "iter": 0}
        orig_call, orig_iter = reportviews.NodeView.__call__, reportviews.NodeView.__iter__

        def counting_call(view, *args, **kwargs):
            counts["call"] += 1
            return orig_call(view, *args, **kwargs)

        def counting_iter(view):
            counts["iter"] += 1
            return orig_iter(view)

        with mock.patch.object(reportviews.NodeView, "__call__", counting_call), \
                mock.patch.object(reportviews.NodeView, "__iter__", counting_iter), \
                mock.patch.object(RepoGraph, "resolve_node", side_effect=AssertionError("linking must not use resolve_node")):
            graph = self.build(files)
        self.assertGreater(len(self.calls(graph)), 0)
        return counts

    def test_resolution_does_not_scan_the_graph_per_relationship(self):
        small, large = self.count_node_scans(4), self.count_node_scans(24)
        self.assertEqual(small, large)
        self.assertLessEqual(small["call"] + small["iter"], 2)
