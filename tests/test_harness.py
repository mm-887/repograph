import harness
import os
import sys
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app import config, main
from app.graph import registry


class TemporaryStorageTests(harness.IsolatedTestCase):
    def test_config_dirs_are_temporary(self):
        real = os.path.normcase(os.path.realpath(harness.REAL_DATA_DIR))
        for value in (config.REPOS_DIR, config.GRAPHS_DIR, config.CHROMA_DIR):
            path = os.path.normcase(os.path.realpath(value))
            self.assertTrue(path.startswith(os.path.normcase(os.path.realpath(self.tmp))))
            self.assertFalse(path.startswith(real))

    def test_registry_starts_empty(self):
        self.assertEqual(registry.REGISTRY, {})

    def test_registry_is_cleared_after_each_test(self):
        class Polluter(harness.IsolatedTestCase):
            def test_pollute(self):
                registry.REGISTRY[("leak", "check")] = object()
                harness.FAKE_VECTOR_STORE.search_result = {"x": 1}

        result = unittest.TestResult()
        Polluter("test_pollute").run(result)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(registry.REGISTRY, {})
        self.assertIsNone(harness.FAKE_VECTOR_STORE.search_result)


class ExternalServicesMockedTests(harness.IsolatedTestCase):
    def test_vector_store_is_the_fake(self):
        import app.graph.vector_store as vs
        self.assertIs(vs, harness.FAKE_VECTOR_STORE)
        self.assertIs(sys.modules["app.graph.vector_store"], harness.FAKE_VECTOR_STORE)

    def test_heavy_libraries_not_loaded_by_app_imports(self):
        import app.main, app.parser.pipeline, app.rag.engine  # noqa: F401
        self.assertNotIn("chromadb", sys.modules)
        self.assertNotIn("sentence_transformers", sys.modules)

    def test_git_clone_is_guarded(self):
        from git import Repo
        with self.assertRaises(AssertionError):
            Repo.clone_from("https://github.com/o/r", self.tmp)

    def test_gemini_client_is_guarded(self):
        from google import genai
        with self.assertRaises(AssertionError):
            genai.Client()

    def test_llm_is_fake(self):
        from app.rag import engine
        self.assertIs(engine.get_llm_provider(), self.llm)


class ProductionDataUntouchedTests(harness.IsolatedTestCase):
    def test_full_flow_leaves_real_data_untouched(self):
        before = harness.snapshot_real_data()

        client = TestClient(main.app)
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        self.assertEqual(client.post("/repos/o/r/index?refresh=false").status_code, 200)
        self.assertEqual(client.get("/repos/o/r/graph", params={"layout": "false"}).status_code, 200)
        graph = registry.get_graph("o", "r")
        node = graph.G.nodes[graph.name_index["helper"][0]]
        harness.FAKE_VECTOR_STORE.search_result = harness.chroma_result([node])
        self.assertEqual(client.post("/repos/o/r/ask", json={"question": "what is helper?"}).status_code, 200)

        self.assertEqual(harness.snapshot_real_data(), before)
        self.assertTrue(os.path.exists(os.path.join(self.graphs_dir, "o_r.pickle")))


if __name__ == "__main__":
    unittest.main()
