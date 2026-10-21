import harness  # noqa: F401  (must be first: neutralizes import-time side effects)
import unittest

from app.graph.store import RepoGraph


def entity(file, name, row=0, type_="function_definition"):
    return {"id": f"{file}:{name}:{row}", "name": name, "type": type_, "file": file,
            "start_line": row, "end_line": row + 1, "code": f"def {name}(): pass"}


class RepoGraphTests(unittest.TestCase):
    def test_add_entity_indexes_name(self):
        g = RepoGraph()
        e = entity("a.py", "foo")
        g.add_entity(e)
        self.assertTrue(g.G.has_node(e["id"]))
        self.assertEqual(g.name_index["foo"], [e["id"]])

    def test_module_gets_basename_and_stem_aliases(self):
        g = RepoGraph()
        e = entity("pkg/util.py", "pkg/util.py", type_="module")
        g.add_entity(e)
        for alias in ("pkg/util.py", "util.py", "util"):
            self.assertEqual(g.name_index[alias], [e["id"]])

    def _chain(self):
        g = RepoGraph()
        a, b, c, d = (entity("m.py", n, i) for i, n in enumerate("abcd"))
        for e in (a, b, c, d):
            g.add_entity(e)
        g.G.add_edge(a["id"], b["id"], type="calls")
        g.G.add_edge(b["id"], c["id"], type="inherits")
        g.G.add_edge(a["id"], d["id"], type="imports")  # not followed by bfs
        return g, a, b, c, d

    def test_callers_and_callees_follow_calls_edges_only(self):
        g, a, b, c, d = self._chain()
        self.assertEqual(g.get_callees(a["id"]), [b["id"]])  # a->d is an import
        self.assertEqual(g.get_callers(b["id"]), [a["id"]])
        self.assertEqual(g.get_callers(c["id"]), [])  # b->c is inheritance
        self.assertEqual(g.get_callees(b["id"]), [])
        self.assertEqual(g.get_callers(d["id"]), [])

    def test_graph_schema_version_marks_the_resolver_rewrite(self):
        from app.graph.store import GRAPH_SCHEMA_VERSION
        self.assertEqual(GRAPH_SCHEMA_VERSION, 2)

    def test_bfs_out_follows_calls_inherits_defines_only(self):
        g, a, b, c, d = self._chain()
        self.assertEqual(g.bfs(a["id"], direction="out"), [a["id"], b["id"], c["id"]])

    def test_bfs_in_follows_predecessors(self):
        g, a, b, c, d = self._chain()
        self.assertEqual(g.bfs(c["id"], direction="in"), [c["id"], b["id"], a["id"]])

    def test_bfs_respects_max_nodes_and_depth(self):
        g, a, b, c, d = self._chain()
        self.assertEqual(g.bfs(a["id"], max_nodes=2), [a["id"], b["id"]])
        self.assertEqual(g.bfs(a["id"], max_depth=1), [a["id"], b["id"]])

    def test_bfs_unknown_seed_returns_none(self):
        self.assertIsNone(RepoGraph().bfs("missing"))


if __name__ == "__main__":
    unittest.main()
