import harness
import os
import pickle
from unittest import mock

from app.github.repo_ref import InvalidRepoError
from app.graph import registry
from app.graph.store import RepoGraph


class RegistryTests(harness.IsolatedTestCase):
    def _graph(self, name):
        g = RepoGraph()
        g.add_entity({"id": f"a.py:{name}:0", "name": name, "type": "function_definition", "file": "a.py",
                      "start_line": 0, "end_line": 1, "code": f"def {name}(): pass"})
        return g

    def test_store_leaves_no_temp_files(self):
        registry.store_graph("o", "r", self._graph("one"))
        self.assertEqual(os.listdir(self.graphs_dir), ["o_r.pickle"])

    def test_failed_write_keeps_old_pickle_cache_and_removes_temp(self):
        old = self._graph("old")
        registry.store_graph("o", "r", old)
        with mock.patch("app.graph.registry.pickle.dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                registry.store_graph("o", "r", self._graph("new"))
        self.assertEqual(os.listdir(self.graphs_dir), ["o_r.pickle"])
        with open(os.path.join(self.graphs_dir, "o_r.pickle"), "rb") as f:
            self.assertIn("old", pickle.load(f).name_index)
        self.assertIs(registry.REGISTRY[("o", "r")], old)

    def test_invalid_names_are_rejected(self):
        for owner, repo in (("o", ".."), ("o_x", "r"), ("o", "a\\b")):
            with self.assertRaises(InvalidRepoError):
                registry.get_graph(owner, repo)
            with self.assertRaises(InvalidRepoError):
                registry.store_graph(owner, repo, self._graph("x"))
