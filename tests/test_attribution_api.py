import harness
from unittest import mock

from fastapi.testclient import TestClient

from app import main
from app.graph.store import RepoGraph, ambiguity_detail, symbol_candidates
from app.llm.interface import LLMEmptyResponse, LLMError, LLMNotConfigured, LLMQuotaExceeded, LLMUnavailable
from app.rag import engine

DUP_FILES = {
    "a.py": "class Foo:\n    def run(self):\n        return helper()\n\n\ndef helper():\n    return 1\n",
    "b.py": "class Bar:\n    def run(self):\n        return 2\n\n\nclass Outer:\n    class Inner:\n        def go(self):\n            return 3\n",
}

DIRECTION_TABLE = [
    ("how does helper work", "out"), ("trace helper", "out"), ("what does helper depend on", "out"),
    ("who calls helper", "in"), ("what calls helper", "in"), ("callers of helper", "in"),
    ("what inherits from Foo", "in"), ("impact of changing helper", "in"), ("uses of helper", "in"),
    ("what depends on helper", "in"),
]


class QueryAmbiguityTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.write_repo("o", "r", DUP_FILES)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        self.graph = main.get_graph("o", "r")

    def query(self, name):
        return self.client.get("/repos/o/r/query", params={"function_name": name})

    def test_unique_name_resolves(self):
        r = self.query("helper")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"function", "callers", "callees", "node_id"})
        self.assertEqual(r.json()["callers"], ["Foo.run"])

    def test_qualified_name_disambiguates(self):
        r = self.query("Foo.run")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["callees"], ["helper"])

    def test_node_id_is_accepted(self):
        node_id = self.graph.name_index["Bar.run"][0]
        r = self.query(node_id)
        self.assertEqual((r.status_code, r.json()["node_id"]), (200, node_id))

    def test_dotted_suffix_finds_nested_definition(self):
        r = self.query("Inner.go")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["node_id"], self.graph.name_index["Outer.Inner.go"][0])

    def test_ambiguous_leaf_is_not_guessed(self):
        self.assertEqual(self.graph.find_symbols("run"), [])  # only "Foo.run"/"Bar.run" exist; leaf alone is not a name
        self.assertEqual(self.query("run").status_code, 404)

    def test_ambiguous_exact_name_is_409_with_candidates(self):
        with mock.patch.object(RepoGraph, "find_symbols", return_value=self.graph.name_index["Foo.run"] + self.graph.name_index["Bar.run"]):
            r = self.query("run")
        self.assertEqual(r.status_code, 409)
        detail = r.json()["detail"]
        self.assertIsInstance(detail, str)
        self.assertIn("'run' is ambiguous: 2 matches", detail)
        self.assertIn("Foo.run (a.py line 2)", detail)
        self.assertIn("Bar.run (b.py line 2)", detail)

    def test_real_duplicate_name_is_409(self):
        # two modules named "util.py" in different folders share one name_index entry
        self.write_repo("o", "dup", {"x/util.py": "def f():\n    pass\n", "y/util.py": "def g():\n    pass\n"})
        self.assertEqual(self.client.post("/repos/o/dup/index?refresh=false").status_code, 200)
        r = self.client.get("/repos/o/dup/query", params={"function_name": "util.py"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("2 matches", r.json()["detail"])

    def test_unknown_is_404(self):
        self.assertEqual(self.query("nope").status_code, 404)

    def test_candidate_list_is_capped_and_counts_the_rest(self):
        g = RepoGraph()
        ids = []
        for i in range(13):
            e = {"id": f"f{i}.py:dup:{i}", "name": "dup", "type": "function_definition", "file": f"f{i}.py",
                 "start_line": i, "end_line": i + 1, "code": "pass"}
            g.add_entity(e)
            ids.append(e["id"])
        self.assertEqual(len(symbol_candidates(g, ids)), 10)
        detail = ambiguity_detail(g, "dup", g.find_symbols("dup"))
        self.assertIn("13 matches", detail)
        self.assertIn("and 3 more", detail)

    def test_candidate_lines_are_one_based_and_modules_have_none(self):
        g = RepoGraph()
        fn = {"id": "m.py:f:4", "name": "f", "type": "function_definition", "file": "m.py", "start_line": 4, "end_line": 5, "code": ""}
        mod = {"id": "m.py:m.py:0", "name": "m.py", "type": "module", "file": "m.py", "start_line": 0, "end_line": 9, "code": ""}
        g.add_entity(fn)
        g.add_entity(mod)
        c = symbol_candidates(g, [fn["id"], mod["id"]])
        self.assertEqual([x["line"] for x in c], [5, None])


class DebugAskDirectionTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.write_repo("o", "r", DUP_FILES)
        self.client.post("/repos/o/r/index?refresh=false")
        graph = main.get_graph("o", "r")
        self.node = graph.G.nodes[graph.name_index["helper"][0]]
        harness.FAKE_VECTOR_STORE.search_result = harness.chroma_result([self.node])

    def test_debug_and_ask_agree_with_the_shared_table(self):
        for question, expected in DIRECTION_TABLE:
            debug = self.client.get("/repos/o/r/debug", params={"question": question}).json()
            ask = self.client.post("/repos/o/r/ask", json={"question": question}).json()
            self.assertEqual(engine.question_direction(question), expected, question)
            self.assertEqual(debug["traversal_direction"], expected, question)
            self.assertEqual(ask["traversal_direction"], expected, question)


class LLMErrorApiTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.write_repo("o", "r", DUP_FILES)
        self.client.post("/repos/o/r/index?refresh=false")
        graph = main.get_graph("o", "r")
        harness.FAKE_VECTOR_STORE.search_result = harness.chroma_result([graph.G.nodes[graph.name_index["helper"][0]]])

    def ask(self):
        return self.client.post("/repos/o/r/ask", json={"question": "how does helper work"})

    def test_error_mapping(self):
        cases = [
            (LLMQuotaExceeded(), 429, "quota"),
            (LLMUnavailable(), 500, "unavailable"),
            (LLMEmptyResponse(), 500, "empty answer"),
            (LLMNotConfigured(), 500, "not configured"),
            (LLMError(), 500, "request failed"),
        ]
        for exc, status, fragment in cases:
            with mock.patch.object(self.llm, "generate_response", side_effect=exc):
                r = self.ask()
            self.assertEqual(r.status_code, status, type(exc).__name__)
            self.assertIn(fragment, r.json()["detail"])
            self.assertNotIn(r.status_code, (502, 503, 504))

    def test_blank_model_output_is_an_error_not_a_null_answer(self):
        self.llm.answer = None
        r = self.ask()
        self.assertEqual(r.status_code, 500)
        self.assertIn("empty answer", r.json()["detail"])

    def test_success_is_unchanged(self):
        r = self.ask()
        self.assertEqual((r.status_code, r.json()["answer"]), (200, "fake answer"))


class McpToolTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        from app import mcp_server
        self.mcp = mcp_server
        client = TestClient(main.app)
        self.write_repo("o", "r", DUP_FILES)
        client.post("/repos/o/r/index?refresh=false")
        self.graph = main.get_graph("o", "r")

    def test_ambiguous_symbol_returns_candidates_with_relative_paths(self):
        both = self.graph.name_index["Foo.run"] + self.graph.name_index["Bar.run"]
        with mock.patch.object(RepoGraph, "find_symbols", return_value=both):
            out = self.mcp.repo_trace_call_flow("o", "r", "run")
        self.assertIn("ambiguous", out["error"])
        self.assertEqual([(c["name"], c["file"], c["line"]) for c in out["candidates"]], [("Foo.run", "a.py", 2), ("Bar.run", "b.py", 2)])
        self.assertTrue(all("node_id" in c for c in out["candidates"]))

    def test_unique_and_unknown_symbols(self):
        self.assertEqual(self.mcp.repo_trace_call_flow("o", "r", "Foo.run")["call_flow"][0], "helper")
        self.assertEqual(self.mcp.repo_find_callers_and_subclasses("o", "r", "nope"), {"error": "Function not found"})

    def test_repo_ask_turns_llm_errors_into_error_dicts(self):
        graph = self.graph
        harness.FAKE_VECTOR_STORE.search_result = harness.chroma_result([graph.G.nodes[graph.name_index["helper"][0]]])
        with mock.patch.object(self.llm, "generate_response", side_effect=LLMQuotaExceeded()):
            out = self.mcp.repo_ask("o", "r", "how does helper work")
        self.assertEqual(out, {"error": LLMQuotaExceeded.message})


if __name__ == "__main__":
    import unittest
    unittest.main()
