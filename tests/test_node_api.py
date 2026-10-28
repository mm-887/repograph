import harness
import os

from fastapi.testclient import TestClient

from app import config, main
from app.graph.registry import store_graph
from app.graph.store import RepoGraph
from unittest import mock


class NodeApiTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        files = dict(harness.SAMPLE_FILES)
        files["dup1.py"] = "def dup():\n    pass\n"
        files["dup2.py"] = "def dup():\n    pass\n"
        self.write_repo("o", "r", files)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        self.nodes = self.client.get("/repos/o/r/graph").json()["nodes"]

    def node_id(self, label, type_=None):
        for n in self.nodes:
            if n["data"]["label"] == label or (n["data"]["type"] == "module" and n["data"]["label"].replace("\\", "/").endswith("/" + label)):
                if type_ is None or n["data"]["type"] == type_:
                    return n["id"]
        raise AssertionError(label)

    def node(self, ident, **kw):
        return self.client.get("/repos/o/r/node", params={"id": ident})

    def test_method_payload(self):
        body = self.node("Base.run").json()
        self.assertEqual(set(body), {"id", "name", "type", "file", "start_line", "end_line", "metrics", "imports", "imported_by", "callers", "callees"})
        self.assertEqual(body["id"], self.node_id("Base.run"))
        self.assertEqual((body["name"], body["type"], body["file"]), ("Base.run", "function_definition", "a.py"))
        self.assertEqual((body["start_line"], body["end_line"]), (7, 8))
        self.assertEqual(body["metrics"], {"complexity": 1, "tokens": 10, "loc": 2})
        self.assertEqual([c["name"] for c in body["callers"]], ["Child.go"])
        self.assertEqual([c["name"] for c in body["callees"]], ["helper"])
        self.assertEqual(body["callees"][0]["id"], self.node_id("helper"))
        self.assertEqual(body["imports"], [])

    def test_lookup_by_exact_node_id(self):
        r = self.node(self.node_id("helper"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["name"], "helper")

    def test_module_lists_imports_with_names(self):
        body = self.node(self.node_id("b.py", "module")).json()
        self.assertEqual(body["name"], "b.py")
        self.assertEqual(body["file"], "b.py")
        self.assertEqual(body["start_line"], 1)
        self.assertEqual(body["imports"], [{"target": self.node_id("helper"), "name": "helper", "names": ["helper"]}])
        self.assertEqual(body["metrics"]["imports"], 1)
        self.assertEqual(body["metrics"]["max_complexity"], 1)

    def test_module_imports_external_module(self):
        body = self.node(self.node_id("a.py", "module")).json()
        self.assertEqual([i["name"] for i in body["imports"]], ["os"])
        self.assertEqual(body["imports"][0]["target"], "os")

    def test_imported_by_lists_the_importing_module(self):
        body = self.node("helper").json()
        self.assertEqual(body["imported_by"], [{"source": self.node_id("b.py", "module"), "name": "b.py", "names": ["helper"]}])
        self.assertEqual(sorted(c["name"] for c in body["callers"]), ["Base.run", "main"])

    def test_external_module_has_no_location_or_metrics(self):
        body = self.node("os").json()
        self.assertEqual(body["type"], "external_module")
        self.assertIsNone(body["file"])
        self.assertIsNone(body["start_line"])
        self.assertIsNone(body["end_line"])
        self.assertIsNone(body["metrics"])
        self.assertEqual(body["imported_by"][0]["name"], "a.py")

    def test_names_and_files_do_not_expose_absolute_paths(self):
        id_keys = {"id", "target", "source"}

        def labels(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key not in id_keys:
                        yield from labels(item)
            elif isinstance(value, list):
                for item in value:
                    yield from labels(item)
            elif isinstance(value, str):
                yield value

        for ident in ("Base.run", "helper", self.node_id("a.py", "module"), self.node_id("b.py", "module")):
            for text in labels(self.node(ident).json()):
                self.assertNotIn("repositories", text.replace("\\", "/"))

    def test_unknown_id_is_404(self):
        r = self.node("nope")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["detail"], "Node not found")

    def test_ambiguous_name_is_409_with_candidates(self):
        r = self.node("dup")
        self.assertEqual(r.status_code, 409)
        detail = r.json()["detail"]
        self.assertIsInstance(detail, str)
        self.assertIn("dup1.py", detail)
        self.assertIn("dup2.py", detail)
        self.assertNotIn(self.repos_dir, detail)

    def test_ambiguous_name_is_resolved_by_exact_id(self):
        ids = [n["id"] for n in self.nodes if n["data"]["label"] == "dup"]
        self.assertEqual(len(ids), 2)
        for ident in ids:
            self.assertEqual(self.node(ident).json()["id"], ident)

    def test_unindexed_repo_is_404(self):
        r = self.client.get("/repos/o/none/node", params={"id": "x"})
        self.assertEqual(r.status_code, 404)

    def test_invalid_repo_and_input_are_400(self):
        self.assertEqual(self.client.get("/repos/bad owner/r/node", params={"id": "x"}).status_code, 400)
        self.assertEqual(self.node("   ").status_code, 400)
        with mock.patch.object(config, "MAX_QUESTION_CHARS", 5):
            self.assertEqual(self.node("123456").status_code, 400)

    def test_missing_id_parameter_is_422(self):
        self.assertEqual(self.client.get("/repos/o/r/node").status_code, 422)


class GraphAdditiveFieldsTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def index_sample(self):
        self.write_repo("o", "r", harness.SAMPLE_FILES)
        self.client.post("/repos/o/r/index?refresh=false")
        return {n["data"]["label"]: n for n in self.client.get("/repos/o/r/graph").json()["nodes"]}

    def test_graph_nodes_gain_file_end_line_and_metrics(self):
        nodes = self.index_sample()
        run = nodes["Base.run"]["data"]
        self.assertEqual(run["file"], "a.py")
        self.assertEqual(run["end_line"], 8)
        self.assertEqual(run["metrics"]["complexity"], 1)
        self.assertEqual(run["label"], "Base.run")
        self.assertEqual(run["type"], "function_definition")

    def test_external_modules_keep_the_old_shape(self):
        nodes = self.index_sample()
        self.assertEqual(set(nodes["os"]["data"]), {"label", "type"})

    def test_graph_without_metrics_still_serves(self):
        graph = RepoGraph()
        graph.add_entity({"type": "function_definition", "name": "f", "id": "/x/repositories/o/r/m.py:f:0", "start_line": 0, "end_line": 2, "file": "/x/repositories/o/r/m.py", "code": "def f(): pass"})
        store_graph("o", "r", graph)
        node = self.client.get("/repos/o/r/graph").json()["nodes"][0]["data"]
        self.assertEqual(node, {"label": "f", "type": "function_definition", "file": "m.py", "end_line": 3})
        detail = self.client.get("/repos/o/r/node", params={"id": "f"})
        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.json()["metrics"])

    def test_indexing_stores_scalar_only_metadata_inputs(self):
        self.index_sample()
        entities = harness.FAKE_VECTOR_STORE.index_calls[-1][2]
        self.assertTrue(all("metrics" in e for e in entities))
        self.assertTrue(any(e["type"] == "module" and "total_complexity" in e["metrics"] for e in entities))


if __name__ == "__main__":
    import unittest
    unittest.main()
