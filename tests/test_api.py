import harness
import os
from unittest import mock

from fastapi.testclient import TestClient

from app import main
from app.github.repo_ref import RepoRef
from app.github.sync import CloneFailed, RepoAlreadyExists
from app.parser.pipeline import index_repo, process_repo


class ApiTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def _index(self, owner="o", repo="r"):
        self.write_repo(owner, repo, harness.SAMPLE_FILES)
        return self.client.post(f"/repos/{owner}/{repo}/index?refresh=false")

    def test_root(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["app"], "RepoGraph")

    def test_index_missing_repo_404(self):
        r = self.client.post("/repos/o/missing/index?refresh=false")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["detail"], "Repo not found")

    def test_index_ok_returns_counts_and_persists(self):
        r = self._index()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["owner"], body["repo_name"]), ("o", "r"))
        self.assertGreater(body["graph"]["nodes"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.graphs_dir, "o_r.pickle")))

    def test_graph_layout_false_shape(self):
        self._index()
        r = self.client.get("/repos/o/r/graph", params={"layout": "false"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["nodes"] and body["edges"])
        node = body["nodes"][0]
        self.assertEqual(set(node), {"id", "data", "position"})
        self.assertEqual(set(node["data"]), {"label", "type", "file", "end_line", "metrics"})
        self.assertEqual(set(node["position"]), {"x", "y"})
        self.assertEqual(set(body["edges"][0]), {"id", "source", "target", "type", "animated", "style"})

    def test_graph_layout_defaults_to_the_cheap_spiral(self):
        self._index()
        with mock.patch.object(main.nx, "spring_layout", side_effect=AssertionError("spring_layout must be opt-in")):
            default = self.client.get("/repos/o/r/graph")
            explicit_false = self.client.get("/repos/o/r/graph", params={"layout": "false"})
        self.assertEqual(default.status_code, 200)
        self.assertEqual(default.json(), explicit_false.json())

    def test_graph_layout_true_runs_spring_layout(self):
        self._index()
        with mock.patch.object(main.nx, "spring_layout", wraps=main.nx.spring_layout) as spring:
            r = self.client.get("/repos/o/r/graph", params={"layout": "true"})
        self.assertEqual(r.status_code, 200)
        spring.assert_called_once()

    def test_graph_edges_carry_relationship_type(self):
        self._index()
        edges = self.client.get("/repos/o/r/graph", params={"layout": "false"}).json()["edges"]
        by_type = {}
        for e in edges:
            by_type.setdefault(e["type"], []).append(e)
        self.assertTrue({"calls", "defines", "inherits", "imports"} <= set(by_type))
        self.assertTrue(all(e["animated"] == (e["type"] == "calls") for e in edges))

    def test_graph_unindexed_404(self):
        self.assertEqual(self.client.get("/repos/o/none/graph").status_code, 404)

    def test_query_callers_and_callees(self):
        self._index()
        r = self.client.get("/repos/o/r/query", params={"function_name": "helper"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        # b.py (the module) imports helper and a.py (the module) defines it; neither is a caller
        self.assertEqual(set(body["callers"]), {"Base.run", "main"})
        self.assertEqual(body["callees"], [])

    def test_query_excludes_inherits_and_defines_neighbours(self):
        self._index()
        body = self.client.get("/repos/o/r/query", params={"function_name": "Base"}).json()
        self.assertEqual(body["callers"], [])  # Child inherits Base, a.py defines it: no calls
        self.assertEqual(body["callees"], [])

    def test_query_unknown_function_404(self):
        self._index()
        r = self.client.get("/repos/o/r/query", params={"function_name": "nope"})
        self.assertEqual(r.status_code, 404)

    def test_debug_not_indexed_returns_200_error(self):
        r = self.client.get("/repos/o/none/debug")
        self.assertEqual(r.status_code, 200)
        self.assertIn("error", r.json())

    def test_debug_indexed_reports_counts(self):
        self._index()
        body = self.client.get("/repos/o/r/debug").json()
        self.assertGreater(body["nodes"], 0)
        self.assertGreater(body["call_edges"], 0)

    def test_search_no_results_404(self):
        r = self.client.get("/repos/o/r/search", params={"query": "x"})
        self.assertEqual(r.status_code, 404)

    def test_search_returns_vector_result(self):
        harness.FAKE_VECTOR_STORE.search_result = {"ids": [["a"]], "documents": [["d"]], "metadatas": [[{}]]}
        r = self.client.get("/repos/o/r/search", params={"query": "x"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["ids"], [["a"]])

    def test_ask_without_context_returns_plain_answer(self):
        r = self.client.post("/repos/o/r/ask", json={"question": "anything"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"answer": "No context found"})
        self.assertEqual(self.llm.calls, [])

    def test_ask_with_context_returns_answer_and_aligned_sources(self):
        self._index()
        graph = main.get_graph("o", "r")
        helper_id = graph.name_index["helper"][0]
        node = graph.G.nodes[helper_id]
        harness.FAKE_VECTOR_STORE.search_result = harness.chroma_result([node])

        question = "how does helper work?"
        r = self.client.post("/repos/o/r/ask", json={"question": question})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["answer"], "fake answer")
        self.assertEqual(body["seed_symbol"], "helper")
        self.assertEqual(body["traversal_direction"], "out")
        self.assertIn("helper", body["traversed_path"])
        self.assertEqual(len(body["sources"]), len(body["traversed_path"]))
        self.assertEqual({"symbol", "file", "lines", "hydrated"}, set(body["sources"][0]))

        self.assertEqual(len(self.llm.calls), 1)
        self.assertIn(question, self.llm.calls[0][1])

    def test_clone_success_indexes(self):
        def fake_clone(url):
            root = self.write_repo("o", "r", harness.SAMPLE_FILES)
            return root, "o", "r"

        with mock.patch.object(main, "clone_repo", side_effect=fake_clone):
            r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["owner"], body["repo_name"]), ("o", "r"))
        self.assertGreater(body["graph"]["nodes"], 0)


    def test_clone_existing_repo_is_reused_and_reindexed(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        path = os.path.join(self.repos_dir, "o", "r")
        with mock.patch.object(main, "clone_repo", side_effect=RepoAlreadyExists(RepoRef("o", "r"), path)):
            r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["full_path"], path)
        self.assertEqual(len(harness.FAKE_VECTOR_STORE.index_calls), 1)

    def test_clone_existing_checkout_with_git_suffix_url_is_reused(self):
        self.make_checkout("o", "r", harness.SAMPLE_FILES)
        for url in ("https://github.com/o/r.git", "https://github.com/o/r.git/", "o/r"):
            r = self.client.post("/repos/clone", json={"repo_url": url})
            self.assertEqual(r.status_code, 200, url)
            self.assertEqual((r.json()["owner"], r.json()["repo_name"]), ("o", "r"))

    def test_clone_failure_is_500_with_sanitized_detail(self):
        with mock.patch.object(main, "clone_repo", side_effect=CloneFailed("Could not clone o/r: nope")):
            r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json()["detail"], "Could not clone o/r: nope")

    def test_clone_unexpected_error_is_generic_500(self):
        with mock.patch.object(main, "clone_repo", side_effect=Exception("secret path")):
            r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json()["detail"], "Clone failed")

    def test_clone_invalid_url_is_400_string_detail_and_nothing_runs(self):
        for url in ("nonsense", "https://github.com/psf", "https://github.com/o/r/tree/main", "file:///etc", "https://gitlab.com/o/r"):
            with mock.patch.object(main, "index_repo") as proc, mock.patch("git.Repo.clone_from") as cf:
                r = self.client.post("/repos/clone", json={"repo_url": url})
            self.assertEqual(r.status_code, 400, url)
            self.assertIsInstance(r.json()["detail"], str)
            proc.assert_not_called()
            cf.assert_not_called()

    def test_clone_suspicious_folder_is_409_and_kept(self):
        folder = os.path.join(self.repos_dir, "o", "r")
        os.makedirs(folder)
        r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 409)
        self.assertIsInstance(r.json()["detail"], str)
        self.assertTrue(os.path.isdir(folder))

    def test_clone_real_flow_publishes_checkout_and_indexes(self):
        def fake_clone_from(url, to, **kwargs):
            self.assertEqual(url, "https://github.com/o/r.git")
            for rel, src in harness.SAMPLE_FILES.items():
                with open(os.path.join(to, rel), "w") as f:
                    f.write(src)
            os.makedirs(os.path.join(to, ".git"))
            with open(os.path.join(to, ".git", "HEAD"), "w") as f:
                f.write("ref: refs/heads/main\n")

        with mock.patch("git.Repo.clone_from", side_effect=fake_clone_from):
            r = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        self.assertEqual(r.status_code, 200)
        self.assertGreater(r.json()["graph"]["nodes"], 0)

    def test_index_invalid_names_are_400_and_never_walk_files(self):
        for owner, repo in (("%2e%2e", "r"), ("o", "%2e%2e"), ("o", "r-"), ("o", "con"), ("o_x", "r"), ("o", "%5C..%5C")):
            with mock.patch("pathlib.Path.rglob", side_effect=AssertionError("rglob")):
                r = self.client.post(f"/repos/{owner}/{repo}/index?refresh=false")
            self.assertEqual(r.status_code, 400, (owner, repo))
            self.assertIsInstance(r.json()["detail"], str)
