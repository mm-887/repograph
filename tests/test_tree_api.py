import harness

from fastapi.testclient import TestClient

from app import main
from app.graph.registry import get_graph
from app.graph.tree import build_tree

FILES = {
    "top.py": "def top():\n    return 1\n",
    "pkg/__init__.py": "",
    "pkg/core.py": "def core(x):\n    if x:\n        return 1\n    return 2\n",
    "pkg/sub/leaf.py": "def leaf():\n    for i in range(3):\n        pass\n",
    "pkg/sub/other.py": "def other():\n    return 0\n",
    "Zed.py": "def zed():\n    return 0\n",
    "alpha.py": "def alpha():\n    return 0\n",
}


def walk(node):
    yield node
    for child in node.get("children", []):
        yield from walk(child)


class TreeApiTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.write_repo("o", "r", FILES)
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        self.tree = self.client.get("/repos/o/r/tree").json()

    def find(self, path):
        for node in walk(self.tree):
            if node["path"] == path:
                return node
        raise AssertionError(path)

    def test_root_shape(self):
        self.assertEqual((self.tree["name"], self.tree["path"], self.tree["type"]), ("r", "", "dir"))
        self.assertEqual(set(self.tree), {"name", "path", "type", "rollup", "children"})
        self.assertEqual(set(self.tree["rollup"]), {"files", "loc", "tokens", "total_complexity", "max_complexity"})

    def test_nested_structure_and_paths(self):
        paths = {n["path"] for n in walk(self.tree)} - {""}
        self.assertEqual(
            paths,
            {"top.py", "Zed.py", "alpha.py", "pkg", "pkg/__init__.py", "pkg/core.py", "pkg/sub", "pkg/sub/leaf.py", "pkg/sub/other.py"},
        )
        self.assertEqual(self.find("pkg/sub")["type"], "dir")
        self.assertEqual(self.find("pkg/sub/leaf.py")["type"], "file")

    def test_children_sorted_folders_first_then_by_name(self):
        self.assertEqual([c["name"] for c in self.tree["children"]], ["pkg", "alpha.py", "top.py", "Zed.py"])
        self.assertEqual([c["name"] for c in self.find("pkg")["children"]], ["sub", "__init__.py", "core.py"])

    def test_file_entries_carry_node_id_and_metrics(self):
        leaf = self.find("pkg/sub/leaf.py")
        self.assertEqual(set(leaf), {"name", "path", "type", "node_id", "metrics"})
        self.assertEqual(leaf["name"], "leaf.py")
        graph = get_graph("o", "r")
        self.assertEqual(graph.G.nodes[leaf["node_id"]]["type"], "module")
        self.assertEqual(leaf["metrics"]["max_complexity"], 2)
        self.assertEqual(leaf["metrics"]["total_complexity"], 3)

    def test_folder_rollups_sum_descendants(self):
        sub, pkg = self.find("pkg/sub"), self.find("pkg")
        leaf, other = self.find("pkg/sub/leaf.py")["metrics"], self.find("pkg/sub/other.py")["metrics"]
        self.assertEqual(sub["rollup"]["files"], 2)
        self.assertEqual(sub["rollup"]["loc"], leaf["loc"] + other["loc"])
        self.assertEqual(sub["rollup"]["tokens"], leaf["tokens"] + other["tokens"])
        self.assertEqual(sub["rollup"]["total_complexity"], leaf["total_complexity"] + other["total_complexity"])
        self.assertEqual(sub["rollup"]["max_complexity"], 2)
        self.assertEqual(pkg["rollup"]["files"], 4)
        self.assertEqual(self.tree["rollup"]["files"], 7)
        self.assertEqual(self.tree["rollup"]["max_complexity"], 2)
        self.assertEqual(self.tree["rollup"]["loc"], sum(n["metrics"]["loc"] for n in walk(self.tree) if n["type"] == "file" and n["metrics"]))

    def test_only_modules_are_listed(self):
        files = [n for n in walk(self.tree) if n["type"] == "file"]
        self.assertEqual(len(files), len(FILES))

    def test_paths_and_names_are_repo_relative(self):
        for node in walk(self.tree):
            self.assertNotIn(self.repos_dir.replace("\\", "/"), node["path"].replace("\\", "/"))
            self.assertNotIn(self.repos_dir.replace("\\", "/"), node["name"].replace("\\", "/"))
            self.assertFalse(node["path"].startswith("/"))
            self.assertNotIn("\\", node["path"])
            self.assertNotIn(":", node["path"])

    def test_graph_without_metrics_still_returns_a_tree(self):
        graph = get_graph("o", "r")
        for _, data in graph.G.nodes(data=True):
            data.pop("metrics", None)
        tree = build_tree(graph, "o", "r")
        files = [n for n in walk(tree) if n["type"] == "file"]
        self.assertEqual(len(files), len(FILES))
        self.assertTrue(all(f["metrics"] is None for f in files))
        self.assertEqual(tree["rollup"], {"files": 7, "loc": 0, "tokens": 0, "total_complexity": 0, "max_complexity": 0})

    def test_unindexed_repo_is_404(self):
        r = self.client.get("/repos/o/missing/tree")
        self.assertEqual(r.status_code, 404)
        self.assertIsInstance(r.json()["detail"], str)

    def test_invalid_repo_id_is_400(self):
        r = self.client.get("/repos/o/bad name/tree")
        self.assertEqual(r.status_code, 400)
        self.assertIsInstance(r.json()["detail"], str)


if __name__ == "__main__":
    import unittest
    unittest.main()
