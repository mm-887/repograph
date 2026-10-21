import harness
import json
import os
from unittest import mock

from app.graph import manifest, registry
from app.graph.store import GRAPH_SCHEMA_VERSION
from app.parser.pipeline import index_repo


class ManifestTests(harness.IsolatedTestCase):
    def _manifest_file(self):
        return os.path.join(self.graphs_dir, "o_r.manifest.json")

    def _read(self):
        with open(self._manifest_file(), encoding="utf-8") as f:
            return json.load(f)

    def test_index_writes_complete_manifest(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        graph = index_repo("o", "r")
        m = self._read()
        self.assertEqual(m["state"], "complete")
        self.assertEqual(m["graph_schema_version"], GRAPH_SCHEMA_VERSION)
        self.assertEqual(m["graph"], {"nodes": graph.G.number_of_nodes(), "edges": graph.G.number_of_edges()})
        self.assertEqual(m["files"], {"parsed": 2, "skipped": 0})
        self.assertIsNone(m["commit_sha"])  # fixture has no git checkout
        self.assertTrue(m["started_at"] and m["completed_at"] and m["index_id"])
        self.assertEqual(m["vectors"]["stale_deleted"], 0)
        self.assertEqual(manifest.index_status("o", "r", graph)["status"], "consistent")
        self.assertEqual(sorted(os.listdir(self.graphs_dir)), ["o_r.manifest.json", "o_r.pickle"])

    def test_commit_sha_is_recorded(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        with mock.patch.object(manifest, "get_commit_sha", return_value="abc123"):
            index_repo("o", "r")
        self.assertEqual(self._read()["commit_sha"], "abc123")
        self.assertEqual(manifest.index_status("o", "r")["commit_sha"], "abc123")

    def test_vector_failure_keeps_old_graph_and_marks_incomplete(self):
        self.write_repo("o", "r", {"a.py": "def one():\n    pass\n"})
        old = index_repo("o", "r")
        self.write_repo("o", "r", {"a.py": "def two():\n    pass\n"})
        with mock.patch("app.parser.pipeline.index_entities", side_effect=RuntimeError("chroma")):
            with self.assertRaises(RuntimeError):
                index_repo("o", "r")
        self.assertIs(registry.REGISTRY[("o", "r")], old)
        registry.REGISTRY.clear()
        self.assertIn("one", registry.get_graph("o", "r").name_index)
        self.assertEqual(self._read()["state"], "indexing")
        self.assertEqual(manifest.index_status("o", "r")["status"], "incomplete")

    def test_pickle_failure_marks_incomplete(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        with mock.patch("app.graph.registry.pickle.dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                index_repo("o", "r")
        self.assertFalse(os.path.exists(os.path.join(self.graphs_dir, "o_r.pickle")))
        self.assertEqual(manifest.index_status("o", "r")["status"], "incomplete")

    def test_no_manifest_is_legacy_and_graph_still_loads(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        graph = index_repo("o", "r")
        os.remove(self._manifest_file())
        registry.REGISTRY.clear()
        self.assertEqual(manifest.index_status("o", "r")["status"], "legacy")
        self.assertEqual(registry.get_graph("o", "r").G.number_of_nodes(), graph.G.number_of_nodes())

    def test_schema_mismatch(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        index_repo("o", "r")
        m = self._read()
        m["graph_schema_version"] = GRAPH_SCHEMA_VERSION + 1
        manifest.write_manifest("o", "r", m)
        self.assertEqual(manifest.index_status("o", "r")["status"], "schema_mismatch")

    def test_graph_count_mismatch(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        graph = index_repo("o", "r")
        m = self._read()
        m["graph"]["nodes"] += 1
        manifest.write_manifest("o", "r", m)
        self.assertEqual(manifest.index_status("o", "r", graph)["status"], "graph_mismatch")

    def test_skipped_files_are_capped_and_relative(self):
        report = {"parsed": 0, "skipped": [{"path": f"f{i}.py", "reason": "too_large"} for i in range(300)]}
        data = manifest.begin_manifest("o", "r", self.tmp, report)
        self.assertEqual(data["files"]["skipped"], 300)
        self.assertEqual(len(data["skipped_files"]), manifest.MAX_SKIPPED_RECORDED)

    def test_manifest_write_failure_leaves_no_temp_file(self):
        with mock.patch("app.graph.manifest.json.dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                manifest.write_manifest("o", "r", {"state": "x"})
        self.assertEqual(os.listdir(self.graphs_dir), [])

    def test_invalid_names_rejected(self):
        from app.github.repo_ref import InvalidRepoError
        with self.assertRaises(InvalidRepoError):
            manifest.manifest_path("o", "..")
