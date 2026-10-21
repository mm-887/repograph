import harness
import os
import pickle

from unittest import mock

from app.github.repo_ref import InvalidRepoError
from app.graph import registry
from app.graph.store import RepoGraph
from app.parser.pipeline import process_repo


class PipelineTests(harness.IsolatedTestCase):
    def _names(self, graph):
        return {d.get("name") for _, d in graph.G.nodes(data=True)}

    def _id(self, graph, name):
        return graph.name_index[name][0]

    def test_process_repo_builds_graph_and_indexes_entities(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        graph = process_repo("o", "r")

        names = self._names(graph)
        self.assertTrue({"helper", "Base", "Base.run", "Child", "Child.go", "main"} <= names)

        helper = self._id(graph, "helper")
        self.assertTrue(graph.G.has_edge(self._id(graph, "Base.run"), helper))
        self.assertTrue(graph.G.has_edge(self._id(graph, "main"), helper))
        self.assertTrue(graph.G.has_edge(self._id(graph, "Child"), self._id(graph, "Base")))
        self.assertEqual(graph.G.edges[self._id(graph, "Child"), self._id(graph, "Base")]["type"], "inherits")

        self.assertEqual(len(harness.FAKE_VECTOR_STORE.index_calls), 1)
        owner, repo, entities = harness.FAKE_VECTOR_STORE.index_calls[0]
        self.assertEqual((owner, repo), ("o", "r"))
        self.assertEqual({e["name"] for e in entities if e["type"] != "module"},
                         {"helper", "Base", "Base.run", "Child", "Child.go", "main"})

    def test_process_repo_reads_only_temp_repos_dir(self):
        self.write_repo("o", "r", {"x.py": "def only_here():\n    pass\n"})
        graph = process_repo("o", "r")
        self.assertIn("only_here", self._names(graph))
        self.assertTrue(all(str(self.tmp) in str(d.get("file", self.tmp)) for _, d in graph.G.nodes(data=True)))

    def test_store_graph_writes_pickle_and_get_graph_reloads(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        graph = process_repo("o", "r")
        registry.store_graph("o", "r", graph)

        pickle_path = os.path.join(self.graphs_dir, "o_r.pickle")
        self.assertTrue(os.path.exists(pickle_path))

        registry.REGISTRY.clear()
        loaded = registry.get_graph("o", "r")
        self.assertIsInstance(loaded, RepoGraph)
        self.assertEqual(loaded.G.number_of_nodes(), graph.G.number_of_nodes())
        self.assertEqual(loaded.G.number_of_edges(), graph.G.number_of_edges())

    def test_get_graph_missing_returns_none(self):
        self.assertIsNone(registry.get_graph("nobody", "nothing"))

    def test_process_repo_rejects_invalid_id_before_walking_files(self):
        for owner, repo in (("..", "r"), ("o", "r-"), ("o", "..")):
            with mock.patch("os.walk", side_effect=AssertionError("walk")):
                with self.assertRaises(InvalidRepoError):
                    process_repo(owner, repo)
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, [])
