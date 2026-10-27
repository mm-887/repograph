import harness
import os

from fastapi.testclient import TestClient

from app import main


class ApiManifestTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def _index(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        return self.client.post("/repos/o/r/index?refresh=false")

    def test_index_response_only_gains_commit_sha_and_manifest_written(self):
        body = self._index().json()
        # commit_sha was added in M7c; "refresh" appears only for ?refresh=true.
        self.assertEqual(set(body), {"message", "owner", "repo_name", "graph", "commit_sha"})
        self.assertTrue(os.path.exists(os.path.join(self.graphs_dir, "o_r.manifest.json")))

    def test_debug_includes_index_status(self):
        self._index()
        index = self.client.get("/repos/o/r/debug").json()["index"]
        self.assertEqual(index["status"], "consistent")
        self.assertEqual(index["files_parsed"], 2)
        self.assertEqual(index["files_skipped"], 0)

    def test_debug_legacy_graph_without_manifest(self):
        self._index()
        os.remove(os.path.join(self.graphs_dir, "o_r.manifest.json"))
        self.assertEqual(self.client.get("/repos/o/r/debug").json()["index"]["status"], "legacy")

    def test_debug_unindexed_still_plain_error(self):
        body = self.client.get("/repos/o/none/debug").json()
        self.assertEqual(list(body), ["error"])
