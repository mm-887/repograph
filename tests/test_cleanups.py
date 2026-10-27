import harness
import importlib.util
import os
import re
from unittest import mock

from fastapi.testclient import TestClient

from app import config, main
from app.github.repo_ref import RepoRef
from app.github.sync import CloneFailed, RepoAlreadyExists, SuspiciousCheckout
from app.graph.store import RepoGraph
from app.rag import engine

CLASSY_FILES = {
    "a.py": (
        "def get_class_name():\n"
        "    return 'x'\n"
        "\n"
        "class Widget:\n"
        "    def test_subclass_types(self):\n"
        "        return get_class_name()\n"
    ),
}


class OptionalTokenTests(harness.IsolatedTestCase):
    def test_config_imports_without_github_token(self):
        spec = importlib.util.spec_from_file_location("config_without_token", config.__file__)
        module = importlib.util.module_from_spec(spec)
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("dotenv.load_dotenv"):
            spec.loader.exec_module(module)
        self.assertIsNone(module.TOKEN)


class GraphNodeTypeTests(harness.IsolatedTestCase):
    def test_graph_returns_stored_types_not_name_heuristic(self):
        client = TestClient(main.app)
        self.write_repo("o", "r", CLASSY_FILES)
        client.post("/repos/o/r/index?refresh=false")
        nodes = client.get("/repos/o/r/graph", params={"layout": "false"}).json()["nodes"]
        types = {n["data"]["label"]: n["data"]["type"] for n in nodes}
        self.assertEqual(types["get_class_name"], "function_definition")
        self.assertEqual(types["Widget"], "class_definition")
        self.assertEqual(types["Widget.test_subclass_types"], "function_definition")
        self.assertNotIn("class", set(types.values()))
        self.assertIn("module", set(types.values()))


class TestPathTests(harness.IsolatedTestCase):
    def test_is_test_path_table(self):
        cases = [
            ("pkg/tests/test_x.py", None, True),
            ("pkg/test/helper.py", None, True),
            ("pkg/test_x.py", None, True),
            ("pkg/x_test.py", None, True),
            ("pkg/conftest.py", None, True),
            ("pkg\\Tests\\x.py", None, True),
            ("pkg/contest.py", None, False),
            ("pkg/latest.py", None, False),
            ("pkg/testing_utils.py", None, False),
            ("pkg/attests/x.py", None, False),
            ("pkg/protests.py", None, False),
            ("", None, False),
            (None, None, False),
            # with a root, only the part below it counts
            ("/work/tests/proj/pkg/mod.py", "/work/tests/proj", False),
            ("/work/tests/proj/tests/test_mod.py", "/work/tests/proj", True),
            ("C:\\Work\\Tests\\proj\\pkg\\mod.py", "c:\\work\\tests\\proj", False),
            ("/work/tests/proj/pkg/mod.py", None, True),
        ]
        for file, root, expected in cases:
            self.assertEqual(engine.is_test_path(file, root), expected, (file, root))

    def test_seed_penalty_ignores_a_tests_folder_above_the_checkout(self):
        def ent(name, file):
            return {"id": f"{file}:{name}:0", "name": name, "type": "function_definition", "file": file,
                    "start_line": 0, "end_line": 1, "code": "pass"}

        root = "/work/tests/proj"
        real, spec = ent("handler", f"{root}/pkg/mod.py"), ent("handler_test_double", f"{root}/tests/test_mod.py")
        g = RepoGraph()
        for e in (real, spec):
            g.add_entity(e)
        res = harness.chroma_result([spec, real])  # the test double ranks first semantically
        self.assertEqual(engine.resolve_seed_node(g, "unrelated question", res, root), real["id"])


class DeadCodeTests(harness.IsolatedTestCase):
    def test_legacy_guessing_resolver_is_gone(self):
        self.assertFalse(hasattr(RepoGraph, "resolve_node"))
        self.assertFalse(hasattr(RepoGraph, "add_relationship"))


class McpCleanupTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        from app import mcp_server
        self.mcp = mcp_server

    def test_sys_path_is_set_before_app_imports(self):
        with open(self.mcp.__file__, encoding="utf-8") as f:
            source = f.read()
        self.assertLess(source.index("sys.path.insert"), re.search(r"^from app", source, re.M).start())

    def test_repo_clone_returns_error_dicts(self):
        ref = RepoRef("o", "r")
        cases = [
            ("not a url", None, "Repository URL"),
            ("o/r", RepoAlreadyExists(ref, "/x"), "already cloned"),
            ("o/r", SuspiciousCheckout(ref, "/x"), "not a valid git checkout"),
            ("o/r", CloneFailed("Clone failed"), "Clone failed"),
        ]
        for url, error, expected in cases:
            patcher = mock.patch.object(self.mcp, "clone_repo", side_effect=error) if error else mock.patch.object(
                self.mcp, "clone_repo", wraps=self.mcp.clone_repo)
            with patcher:
                out = self.mcp.repo_clone(url)
            self.assertIn(expected, out["error"], url)
            self.assertEqual(set(out), {"error"})

    def test_repo_clone_success_shape_is_unchanged(self):
        with mock.patch.object(self.mcp, "clone_repo", return_value=("/p", "o", "r")):
            self.assertEqual(self.mcp.repo_clone("o/r"), {
                "message": "Repository cloned successfully", "full_path": "/p", "owner": "o", "repo_name": "r"})


if __name__ == "__main__":
    import unittest
    unittest.main()
