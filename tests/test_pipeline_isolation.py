import harness
import os
import sys
from unittest import mock

from app import config
import app.parser.pipeline as pipeline
from app.parser.extractor import extract_entities
from app.parser.pipeline import build_graph
from app.parser.python_parser import parser


class PipelineIsolationTests(harness.IsolatedTestCase):
    def _names(self, graph):
        return {d.get("name") for _, d in graph.G.nodes(data=True)}

    def _skips(self, report):
        return {s["path"]: s["reason"] for s in report["skipped"]}

    def test_invalid_utf8_is_decoded_tolerantly(self):
        root = self.write_repo("o", "r", {"good.py": "def good():\n    pass\n", "bad.py": "x = 1\n"})
        with open(os.path.join(root, "bad.py"), "wb") as f:
            f.write(b"def caf\xe9():\n    pass\nimport m\xff\n")
        graph, _, report = build_graph("o", "r")
        self.assertIn("good", self._names(graph))
        self.assertEqual(report["parsed"], 2)
        self.assertEqual(report["skipped"], [])

    def test_extraction_failure_skips_only_that_file(self):
        self.write_repo("o", "r", {"good.py": "def good():\n    pass\n", "boom.py": "def boom():\n    pass\n"})
        real = pipeline.extract_entities

        def flaky(tree, path):
            if path.endswith("boom.py"):
                raise AttributeError("no name")
            return real(tree, path)

        with mock.patch.object(pipeline, "extract_entities", side_effect=flaky):
            graph, _, report = build_graph("o", "r")
        self.assertEqual(self._skips(report), {"boom.py": "extract_error:AttributeError"})
        self.assertIn("good", self._names(graph))
        self.assertNotIn("boom", self._names(graph))

    def test_parse_failure_skips_only_that_file(self):
        self.write_repo("o", "r", {"good.py": "def good():\n    pass\n", "boom.py": "x = 1\n"})
        real = pipeline.parse_python_file

        def flaky(path):
            if str(path).endswith("boom.py"):
                raise OSError("denied")
            return real(path)

        with mock.patch.object(pipeline, "parse_python_file", side_effect=flaky):
            graph, _, report = build_graph("o", "r")
        self.assertEqual(self._skips(report), {"boom.py": "parse_error:OSError"})
        self.assertIn("good", self._names(graph))

    def test_recursion_error_skips_only_that_file(self):
        depth = 400
        deep = "x = " + "(" * depth + "1" + ")" * depth + "\n"
        self.write_repo("o", "r", {"good.py": "def good():\n    pass\n", "deep.py": deep})
        real = pipeline.extract_entities

        def limited(tree, path):
            old = sys.getrecursionlimit()
            sys.setrecursionlimit(120 if path.endswith("deep.py") else old)
            try:
                return real(tree, path)
            finally:
                sys.setrecursionlimit(old)

        with mock.patch.object(pipeline, "extract_entities", side_effect=limited):
            graph, _, report = build_graph("o", "r")
        self.assertEqual(self._skips(report), {"deep.py": "extract_error:RecursionError"})
        self.assertIn("good", self._names(graph))

    def test_oversized_file_is_skipped(self):
        self.write_repo("o", "r", {"good.py": "def good():\n    pass\n", "huge.py": "# " + "x" * 200 + "\n"})
        with mock.patch.object(config, "INDEX_MAX_FILE_BYTES", 100):
            graph, _, report = build_graph("o", "r")
        self.assertEqual(self._skips(report), {"huge.py": "too_large"})
        self.assertEqual(report["parsed"], 1)

    def test_excluded_directories_are_not_traversed(self):
        self.write_repo("o", "r", {
            "keep.py": "def keep():\n    pass\n",
            "src/build/inner.py": "def inner():\n    pass\n",
            ".git/x.py": "def git_x():\n    pass\n",
            "venv/lib/v.py": "def venv_f():\n    pass\n",
            "node_modules/n.py": "def node_f():\n    pass\n",
            "pkg/__pycache__/c.py": "def cache_f():\n    pass\n",
            "lib/site-packages/s.py": "def site_f():\n    pass\n",
            "build/b.py": "def build_f():\n    pass\n",
            "dist/d.py": "def dist_f():\n    pass\n",
            "myenv/pyvenv.cfg": "home = /usr\n",
            "myenv/lib/e.py": "def env_f():\n    pass\n",
        })
        graph, _, report = build_graph("o", "r")
        names = self._names(graph)
        self.assertTrue({"keep", "inner"} <= names)
        for excluded in ("git_x", "venv_f", "node_f", "cache_f", "site_f", "build_f", "dist_f", "env_f"):
            self.assertNotIn(excluded, names)
        self.assertEqual(report["skipped"], [])
        self.assertEqual(report["parsed"], 2)

    def test_symlink_escaping_checkout_is_skipped(self):
        root = self.write_repo("o", "r", {"good.py": "def good():\n    pass\n"})
        outside = os.path.join(self.tmp, "outside.py")
        with open(outside, "w") as f:
            f.write("def leaked():\n    pass\n")
        try:
            os.symlink(outside, os.path.join(root, "link.py"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        graph, _, report = build_graph("o", "r")
        self.assertEqual(self._skips(report), {"link.py": "outside_repo"})
        self.assertNotIn("leaked", self._names(graph))

    def test_extractor_skips_unnamed_definition(self):
        tree = parser.parse(b"def (:\n    pass\ndef ok():\n    pass\n")
        entities, _ = extract_entities(tree, "x.py")
        self.assertIn("ok", {e["name"] for e in entities})
