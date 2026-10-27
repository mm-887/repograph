import harness
import os
from unittest import mock

from fastapi.testclient import TestClient

from app import config, main
from app.graph.registry import get_graph
from app.parser import pipeline


class TextLimitTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        self.client.post("/repos/o/r/index?refresh=false")
        harness.FAKE_VECTOR_STORE.reset()

    def _text(self, n):
        return "a" * n

    def test_ask_boundary(self):
        limit = config.MAX_QUESTION_CHARS
        over = self.client.post("/repos/o/r/ask", json={"question": self._text(limit + 1)})
        self.assertEqual(over.status_code, 400)
        self.assertIn("too long", over.json()["detail"])
        self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls, [])
        self.assertEqual(self.llm.calls, [])

        at = self.client.post("/repos/o/r/ask", json={"question": self._text(limit)})
        self.assertNotEqual(at.status_code, 400)
        self.assertEqual(len(harness.FAKE_VECTOR_STORE.search_calls), 1)

    def test_ask_empty_is_400_without_search(self):
        for q in ("", "   "):
            r = self.client.post("/repos/o/r/ask", json={"question": q})
            self.assertEqual(r.status_code, 400)
            self.assertIsInstance(r.json()["detail"], str)
        self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls, [])

    def test_search_boundary(self):
        limit = config.MAX_QUESTION_CHARS
        r = self.client.get("/repos/o/r/search", params={"query": self._text(limit + 1)})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls, [])
        self.client.get("/repos/o/r/search", params={"query": self._text(limit)})
        self.assertEqual(len(harness.FAKE_VECTOR_STORE.search_calls), 1)

    def test_debug_question_bound_but_empty_allowed(self):
        self.assertEqual(self.client.get("/repos/o/r/debug").status_code, 200)
        r = self.client.get("/repos/o/r/debug", params={"question": self._text(config.MAX_QUESTION_CHARS + 1)})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls, [])

    def test_query_symbol_boundary(self):
        limit = config.MAX_SYMBOL_CHARS
        over = self.client.get("/repos/o/r/query", params={"function_name": self._text(limit + 1)})
        self.assertEqual(over.status_code, 400)
        at = self.client.get("/repos/o/r/query", params={"function_name": self._text(limit)})
        self.assertEqual(at.status_code, 404)  # within bounds, just not a symbol
        self.assertEqual(self.client.get("/repos/o/r/query", params={"function_name": ""}).status_code, 400)


class WorkloadLimitTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def _patch(self, **values):
        for name, value in values.items():
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_file_count_cap_boundary(self):
        self.write_repo("o", "r", {"a.py": "x = 1\n", "b.py": "y = 2\n"})
        self._patch(INDEX_MAX_FILES=2)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        self._patch(INDEX_MAX_FILES=1)
        r = self.client.post("/repos/o/r/index?refresh=false")
        self.assertEqual(r.status_code, 413)
        self.assertIsInstance(r.json()["detail"], str)

    def test_total_bytes_cap_boundary(self):
        self.write_repo("o", "r", {"a.py": "x = 1\n"})
        size = os.path.getsize(os.path.join(self.repos_dir, "o", "r", "a.py"))
        self._patch(INDEX_MAX_TOTAL_BYTES=size)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        self._patch(INDEX_MAX_TOTAL_BYTES=size - 1)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 413)

    def test_rejected_index_touches_nothing(self):
        self.write_repo("o", "r", {"a.py": "def f():\n    return 1\n"})
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        pickle_path = os.path.join(self.graphs_dir, "o_r.pickle")
        manifest_path = os.path.join(self.graphs_dir, "o_r.manifest.json")
        before = {p: os.stat(p).st_mtime_ns for p in (pickle_path, manifest_path)}
        harness.FAKE_VECTOR_STORE.reset()
        self._patch(INDEX_MAX_FILES=0)

        r = self.client.post("/repos/o/r/index?refresh=false")
        self.assertEqual(r.status_code, 413)
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, [])
        self.assertEqual({p: os.stat(p).st_mtime_ns for p in before}, before)
        self.assertIsNotNone(get_graph("o", "r"))

    def test_clone_over_cap_is_413_and_keeps_checkout(self):
        def fake(url, to, **kwargs):
            os.makedirs(os.path.join(to, ".git"))
            with open(os.path.join(to, ".git", "HEAD"), "w") as f:
                f.write("ref: refs/heads/main\n")
            with open(os.path.join(to, "a.py"), "w") as f:
                f.write("x = 1\n")

        self._patch(INDEX_MAX_FILES=0)
        with mock.patch("git.Repo.clone_from", side_effect=fake):
            r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 413)
        self.assertTrue(os.path.isfile(os.path.join(self.repos_dir, "o", "r", ".git", "HEAD")))
        self.assertFalse(os.path.exists(os.path.join(self.graphs_dir, "o_r.pickle")))

    def test_excluded_dirs_do_not_count(self):
        self.write_repo("o", "r", {"a.py": "x = 1\n", "node_modules/pkg/b.py": "y = 2\n", ".venv/c.py": "z = 3\n"})
        self._patch(INDEX_MAX_FILES=1)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)

    def test_clone_is_shallow(self):
        seen = {}

        def fake(url, to, **kwargs):
            seen.update(kwargs)
            os.makedirs(os.path.join(to, ".git"))
            with open(os.path.join(to, ".git", "HEAD"), "w") as f:
                f.write("ref: refs/heads/main\n")

        with mock.patch("git.Repo.clone_from", side_effect=fake):
            self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(seen, {"depth": 1})


class McpLimitTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        from app import mcp_server
        self.mcp = mcp_server

    def test_search_limit_is_clamped(self):
        for requested, expected in ((1000, config.MCP_MAX_SEARCH_RESULTS), (0, 1), (-5, 1), (7, 7)):
            harness.FAKE_VECTOR_STORE.reset()
            self.mcp.repo_search_symbols("o", "r", "q", limit=requested)
            self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls[-1][3], expected)

    def test_search_rejects_empty_and_oversized_query(self):
        out = self.mcp.repo_search_symbols("o", "r", "x" * (config.MAX_QUESTION_CHARS + 1))
        self.assertIn("too long", out["error"])
        self.assertIn("empty", self.mcp.repo_search_symbols("o", "r", " ")["error"])
        self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls, [])

    def test_ask_rejects_oversized_question_before_the_engine(self):
        with mock.patch.object(self.mcp, "answer_question") as engine:
            out = self.mcp.repo_ask("o", "r", "x" * (config.MAX_QUESTION_CHARS + 1))
            self.assertIn("too long", out["error"])
            self.assertIn("empty", self.mcp.repo_ask("o", "r", "")["error"])
        engine.assert_not_called()


if __name__ == "__main__":
    import unittest
    unittest.main()
