import harness
import os
import pickle
from unittest import mock

from app.graph import manifest, registry
from app.graph.store import RepoGraph


class RegistryRefreshTests(harness.IsolatedTestCase):
    def _graph(self, name):
        g = RepoGraph()
        g.add_entity({"id": f"a.py:{name}:0", "name": name, "type": "function_definition", "file": "a.py",
                      "start_line": 0, "end_line": 1, "code": f"def {name}(): pass"})
        return g

    def _path(self):
        return os.path.join(self.graphs_dir, "o_r.pickle")

    def _write_externally(self, obj_or_bytes):
        """Replace the pickle the way another process would: without going through store_graph."""
        data = obj_or_bytes if isinstance(obj_or_bytes, bytes) else pickle.dumps(obj_or_bytes)
        with open(self._path(), "wb") as f:
            f.write(data)
        st = os.stat(self._path())
        os.utime(self._path(), ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    def test_cache_refreshes_when_pickle_changes_externally(self):
        registry.store_graph("o", "r", self._graph("old"))
        self._write_externally(self._graph("new"))
        graph = registry.get_graph("o", "r")
        self.assertIn("new", graph.name_index)
        self.assertIs(registry.get_graph("o", "r"), graph)

    def test_unchanged_pickle_is_not_reloaded(self):
        registry.store_graph("o", "r", self._graph("one"))
        with mock.patch("app.graph.registry.pickle.load", side_effect=AssertionError("reloaded")):
            registry.get_graph("o", "r")
            registry.get_graph("o", "r")

    def test_corrupt_replacement_keeps_cached_graph_and_is_not_retried(self):
        old = self._graph("old")
        registry.store_graph("o", "r", old)
        self._write_externally(b"not a pickle")
        with self.assertLogs("app.graph.registry", level="ERROR"):
            self.assertIs(registry.get_graph("o", "r"), old)
        with mock.patch("app.graph.registry.pickle.load", side_effect=AssertionError("retried")):
            self.assertIs(registry.get_graph("o", "r"), old)
        self._write_externally(self._graph("fixed"))
        self.assertIn("fixed", registry.get_graph("o", "r").name_index)

    def test_non_graph_pickle_keeps_cached_graph(self):
        old = self._graph("old")
        registry.store_graph("o", "r", old)
        self._write_externally({"not": "a graph"})
        with self.assertLogs("app.graph.registry", level="ERROR"):
            self.assertIs(registry.get_graph("o", "r"), old)

    def test_missing_pickle_keeps_cached_graph(self):
        old = self._graph("old")
        registry.store_graph("o", "r", old)
        os.remove(self._path())
        self.assertIs(registry.get_graph("o", "r"), old)

    def test_corrupt_pickle_without_cache_still_raises(self):
        self._write_externally(b"not a pickle")
        with self.assertRaises(Exception):
            registry.get_graph("o", "r")

    def test_reload_warns_when_index_is_not_consistent(self):
        registry.store_graph("o", "r", self._graph("old"))
        manifest.write_manifest("o", "r", {"state": "indexing"})
        self._write_externally(self._graph("new"))
        with self.assertLogs("app.graph.registry", level="WARNING") as logs:
            registry.get_graph("o", "r")
        self.assertTrue(any("incomplete" in line for line in logs.output))
