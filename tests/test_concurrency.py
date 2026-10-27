import harness
import threading
from unittest import mock

from fastapi.testclient import TestClient

from app import main
from app.github.sync import CloneFailed
from app.parser.pipeline import index_repo as real_process_repo

URL = "https://github.com/o/r"


class ConcurrencyTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.make_checkout("o", "r", harness.SAMPLE_FILES)
        self.entered = threading.Event()
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        self.threads = []

    def _blocking_process(self, owner, repo):
        self.entered.set()
        self.assertTrue(self.release.wait(timeout=10))
        return real_process_repo(owner, repo)

    def _start(self, method, path, results, key, **kwargs):
        def run():
            results[key] = getattr(TestClient(main.app), method)(path, **kwargs)
        t = threading.Thread(target=run)
        t.start()
        self.threads.append(t)

    def _finish(self):
        self.release.set()
        for t in self.threads:
            t.join(timeout=10)

    def _assert_conflict(self, response):
        self.assertEqual(response.status_code, 409)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertIn("already being", response.json()["detail"])

    def test_concurrent_index_second_is_409(self):
        results = {}
        with mock.patch.object(main, "index_repo", side_effect=self._blocking_process) as proc:
            self._start("post", "/repos/o/r/index?refresh=false", results, "a")
            self.assertTrue(self.entered.wait(timeout=10))
            self._assert_conflict(self.client.post("/repos/o/r/index?refresh=false"))
            self._finish()
            self.assertEqual(proc.call_count, 1)
        self.assertEqual(results["a"].status_code, 200)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)

    def test_concurrent_clone_second_is_409(self):
        results = {}
        with mock.patch.object(main, "index_repo", side_effect=self._blocking_process) as proc:
            self._start("post", "/repos/clone", results, "a", json={"repo_url": URL})
            self.assertTrue(self.entered.wait(timeout=10))
            self._assert_conflict(self.client.post("/repos/clone", json={"repo_url": "o/r.git"}))
            self._finish()
            self.assertEqual(proc.call_count, 1)
        self.assertEqual(results["a"].status_code, 200)

    def test_clone_and_index_conflict(self):
        results = {}
        with mock.patch.object(main, "index_repo", side_effect=self._blocking_process):
            self._start("post", "/repos/clone", results, "a", json={"repo_url": URL})
            self.assertTrue(self.entered.wait(timeout=10))
            self._assert_conflict(self.client.post("/repos/O/R/index?refresh=false"))
            self._finish()

    def test_different_repos_run_concurrently(self):
        self.make_checkout("o", "other", harness.SAMPLE_FILES)
        both = threading.Barrier(2, timeout=10)
        results = {}

        def process(owner, repo):
            both.wait()  # only passes if both are inside process_repo at once
            return real_process_repo(owner, repo)

        with mock.patch.object(main, "index_repo", side_effect=process):
            self._start("post", "/repos/o/r/index?refresh=false", results, "a")
            self._start("post", "/repos/o/other/index?refresh=false", results, "b")
            self._finish()
        self.assertEqual(results["a"].status_code, 200)
        self.assertEqual(results["b"].status_code, 200)

    def test_lock_released_after_index_failure(self):
        client = TestClient(main.app, raise_server_exceptions=False)
        with mock.patch.object(main, "index_repo", side_effect=RuntimeError("boom")):
            self.assertEqual(client.post("/repos/o/r/index?refresh=false").status_code, 500)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)

    def test_lock_released_after_clone_failure(self):
        with mock.patch.object(main, "clone_repo", side_effect=CloneFailed("nope")):
            self.assertEqual(self.client.post("/repos/clone", json={"repo_url": URL}).status_code, 500)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)

    def test_reads_serve_last_graph_while_indexing(self):
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        results = {}
        with mock.patch.object(main, "index_repo", side_effect=self._blocking_process):
            self._start("post", "/repos/o/r/index?refresh=false", results, "a")
            self.assertTrue(self.entered.wait(timeout=10))
            r = self.client.get("/repos/o/r/graph", params={"layout": "false"})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["nodes"])
            self._finish()

    def test_read_routes_reject_invalid_names(self):
        for owner, repo in (("a_b", "r"), ("o", "%2e%2e"), ("o", "%5C..%5C")):
            base = f"/repos/{owner}/{repo}"
            responses = [
                self.client.get(f"{base}/graph"),
                self.client.get(f"{base}/query", params={"function_name": "x"}),
                self.client.get(f"{base}/search", params={"query": "x"}),
                self.client.post(f"{base}/ask", json={"question": "x"}),
                self.client.get(f"{base}/debug"),
            ]
            for r in responses:
                self.assertEqual(r.status_code, 400, (owner, repo, r.request.url))
                self.assertIsInstance(r.json()["detail"], str)

    def test_debug_unindexed_valid_repo_still_200_error(self):
        r = self.client.get("/repos/o/none/debug")
        self.assertEqual(r.status_code, 200)
        self.assertIn("error", r.json())
