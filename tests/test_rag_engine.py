import harness
import re
from unittest import mock

from app import config
from app.graph.store import RepoGraph
from app.llm.interface import LLMEmptyResponse
from app.rag import engine


def entity(name, code="pass", type_="function_definition", file="m.py", start=0, end=1):
    return {"id": f"{file}:{name}:{start}", "name": name, "type": type_, "file": file,
            "start_line": start, "end_line": end, "code": code}


def make_graph(entities, rels=()):
    g = RepoGraph()
    for e in entities:
        g.add_entity(e)
    for src, dst, kind in rels:
        g.G.add_edge(src["id"], dst["id"], type=kind)
    return g


def section(prompt, tag):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", prompt, re.S)
    return m.group(1) if m else ""


class RagEngineTests(harness.IsolatedTestCase):
    def ask(self, graph, hits, question="how does alpha work"):
        harness.FAKE_VECTOR_STORE.search_result = harness.chroma_result(hits) if hits is not None else None
        with mock.patch.object(engine, "get_graph", return_value=graph):
            result = engine.answer_question("o", "r", question)
        prompt = self.llm.calls[-1][1] if self.llm.calls else None
        return result, prompt

    def simple_graph(self):
        alpha = entity("alpha", "def alpha(): beta()", start=0)
        beta = entity("beta", "def beta(): pass", start=5)
        gamma = entity("gamma", "GAMMA_BODY", file="other.py", start=0)
        return alpha, beta, gamma, make_graph([alpha, beta, gamma], [(alpha, beta, "calls")])

    def test_vector_hit_outside_traversal_is_in_prompt_but_not_sources(self):
        alpha, beta, gamma, g = self.simple_graph()
        result, prompt = self.ask(g, [alpha, gamma])
        self.assertIn("GAMMA_BODY", section(prompt, "semantically_related"))
        self.assertNotIn("GAMMA_BODY", section(prompt, "code_snippets"))
        self.assertEqual(result["traversed_path"], ["alpha", "beta"])
        self.assertEqual([s["symbol"] for s in result["sources"]], result["traversed_path"])

    def test_hit_already_in_traversal_is_not_repeated(self):
        alpha, beta, gamma, g = self.simple_graph()
        _, prompt = self.ask(g, [alpha, beta])
        self.assertEqual(section(prompt, "semantically_related").strip(), "")
        self.assertEqual(prompt.count("def beta(): pass"), 1)

    def test_extra_hits_are_capped(self):
        alpha, beta, _, _ = self.simple_graph()
        extras = [entity(f"x{i}", f"XBODY{i}", file=f"x{i}.py") for i in range(4)]
        g = make_graph([alpha, beta] + extras, [(alpha, beta, "calls")])
        _, prompt = self.ask(g, [alpha] + extras)
        related = section(prompt, "semantically_related")
        self.assertEqual(sum(f"XBODY{i}" in related for i in range(4)), config.RAG_MAX_EXTRA_VECTOR_HITS)

    def test_chunks_of_one_entity_collapse_to_best_rank(self):
        a, b = entity("a_fn", file="a.py"), entity("b_fn", file="b.py")
        g = make_graph([a, b])
        res = harness.chroma_result([a, b, a])
        hits = engine.collapse_vector_hits(g, res)
        self.assertEqual([(h["node_id"], h["rank"]) for h in hits], [(a["id"], 0), (b["id"], 1)])

    def test_later_chunk_does_not_lower_seed_score(self):
        a, b = entity("a_fn", file="a.py"), entity("b_fn", file="b.py")
        g = make_graph([a, b])
        # a is the top hit again at rank 4; the old code overwrote its score with 0.4 and picked b.
        res = harness.chroma_result([a, b, entity("c1", file="c1.py"), entity("c2", file="c2.py"), a])
        self.assertEqual(engine.resolve_seed_node(g, "unrelated question", res), a["id"])

    def test_short_and_stop_tokens_do_not_pick_module(self):
        module = entity("a.py", "x = 1", type_="module", file="a.py")
        compute = entity("compute", "def compute(): pass", file="c.py")
        g = make_graph([module, compute])
        self.assertIn("a", g.name_index)
        res = harness.chroma_result([compute])
        self.assertEqual(engine.resolve_seed_node(g, "what does a do in the flow", res), compute["id"])

    def test_ambiguous_name_loses_to_unique_semantic_hit(self):
        runs = [entity("run", "def run(): pass", file=f"f{i}.py") for i in range(4)]
        process = entity("process", "def process(): pass", file="p.py")
        g = make_graph(runs + [process])
        self.assertEqual(engine.resolve_seed_node(g, "run the thing", harness.chroma_result([process])), process["id"])

    def test_unique_name_still_wins_lexically(self):
        alpha, _, gamma, g = self.simple_graph()
        self.assertEqual(engine.resolve_seed_node(g, "how does alpha work", harness.chroma_result([gamma])), alpha["id"])

    def test_oversized_function_is_truncated_with_marker_and_lines_kept(self):
        big = entity("alpha", "def alpha():\n" + "    x = 1\n" * 2000, start=3, end=2003)
        g = make_graph([big])
        with mock.patch.object(config, "RAG_SNIPPET_CHAR_LIMIT", 1000):
            result, prompt = self.ask(g, [big])
        self.assertIn("[truncated: showing 1000 of", prompt)
        self.assertLess(len(section(prompt, "code_snippets")), 1500)
        self.assertEqual(result["sources"][0]["lines"], "4-2004")  # stored rows 3-2003, reported 1-based
        self.assertEqual(result["sources"][0]["hydrated"], "full_code")

    def test_oversized_module_seed_uses_outline(self):
        module = entity("big.py", "import os\n" + "# filler\n" * 3000, type_="module", file="big.py", start=0, end=3001)
        f1 = entity("first", "def first(a, b):\n    return a", file="big.py", start=2, end=3)
        f2 = entity("second", "class second:\n    pass", type_="class_definition", file="big.py", start=5, end=6)
        g = make_graph([module, f1, f2], [(module, f1, "defines"), (module, f2, "defines")])
        with mock.patch.object(config, "RAG_SNIPPET_CHAR_LIMIT", 2000):
            result, prompt = self.ask(g, [module], question="explain big.py")
        snippets = section(prompt, "code_snippets")
        self.assertIn("Module outline", snippets)
        self.assertIn("def first(a, b):", snippets)
        self.assertNotIn("# filler", snippets)
        self.assertEqual(result["sources"][0]["hydrated"], "metadata")

    def test_prompt_context_stays_within_budget(self):
        callees = [entity(f"callee{i}", "def f():\n" + "    y = 2\n" * 400, file=f"c{i}.py") for i in range(10)]
        alpha = entity("alpha", "def alpha():\n" + "    z = 3\n" * 400)
        extras = [entity(f"extra{i}", "E" * 3000, file=f"e{i}.py") for i in range(3)]
        g = make_graph([alpha] + callees + extras, [(alpha, c, "calls") for c in callees])
        with mock.patch.object(config, "RAG_CONTEXT_CHAR_BUDGET", 6000), mock.patch.object(config, "RAG_SNIPPET_CHAR_LIMIT", 2500):
            result, prompt = self.ask(g, [alpha] + extras)
        total = sum(len(section(prompt, t).strip()) for t in ("code_snippets", "graph_relationships", "semantically_related"))
        self.assertLessEqual(total, 6000)
        self.assertEqual(len(result["sources"]), len(result["traversed_path"]))

    def test_budget_exhaustion_is_marked_and_sources_stay_honest(self):
        callees = [entity(f"callee{i}", "def f():\n" + "    y = 2\n" * 400, file=f"c{i}.py") for i in range(6)]
        alpha = entity("alpha", "def alpha():\n" + "    z = 3\n" * 400)
        g = make_graph([alpha] + callees, [(alpha, c, "calls") for c in callees])
        with mock.patch.object(config, "RAG_CONTEXT_CHAR_BUDGET", 1500), mock.patch.object(config, "RAG_SNIPPET_CHAR_LIMIT", 1200):
            result, prompt = self.ask(g, [alpha])
        total = sum(len(section(prompt, t).strip()) for t in ("code_snippets", "graph_relationships", "semantically_related"))
        self.assertLessEqual(total, 1500)
        self.assertIn("omitted: context budget reached", prompt)
        self.assertLess(sum(s["hydrated"] == "full_code" for s in result["sources"]), len(result["sources"]))

    def test_empty_search_returns_plain_string_without_llm(self):
        _, _, _, g = self.simple_graph()
        result, prompt = self.ask(g, None)
        self.assertEqual(result, "No context found")
        self.assertIsNone(prompt)

    def test_missing_seed_falls_back_with_deduplicated_chunks_and_no_sources(self):
        orphan = entity("orphan", "ORPHAN_BODY", file="o.py")
        g = make_graph([])
        res = harness.chroma_result([orphan, orphan])
        harness.FAKE_VECTOR_STORE.search_result = res
        with mock.patch.object(engine, "get_graph", return_value=g):
            result = engine.answer_question("o", "r", "something")
        prompt = self.llm.calls[-1][1]
        self.assertEqual(prompt.count("ORPHAN_BODY"), 1)
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["traversed_path"], [])
        self.assertIsNone(result["seed_symbol"])

    def test_failed_traversal_and_missing_metadata_do_not_crash(self):
        alpha, beta, _, g = self.simple_graph()
        with mock.patch.object(g, "bfs", return_value=None):
            result, _ = self.ask(g, [alpha])
        # the seed's code is in the prompt, so the fallback cites it (it is a verified graph entity)
        self.assertEqual([s["symbol"] for s in result["sources"]], ["alpha"])
        self.assertEqual(result["traversed_path"], ["alpha"])
        harness.FAKE_VECTOR_STORE.search_result = {"ids": [["x"]], "documents": [["DOC_ONLY"]], "metadatas": [[{}]]}
        with mock.patch.object(engine, "get_graph", return_value=g):
            result = engine.answer_question("o", "r", "zzz")
        self.assertIn("DOC_ONLY", self.llm.calls[-1][1])
        self.assertEqual(result["sources"], [])

    def test_no_graph_does_not_crash(self):
        alpha = entity("alpha")
        result, prompt = self.ask(None, [alpha])
        self.assertIn("pass", prompt)
        self.assertEqual(result["sources"], [])

    def test_source_schema_matches_frontend(self):
        alpha, beta, gamma, g = self.simple_graph()
        result, _ = self.ask(g, [alpha, gamma])
        self.assertEqual(set(result), {"answer", "seed_symbol", "traversal_direction", "traversed_path", "sources"})
        for s in result["sources"]:
            self.assertEqual(set(s), {"symbol", "file", "lines", "hydrated"})
            self.assertIn(s["hydrated"], ("full_code", "metadata"))
        self.assertEqual(len(result["sources"]), len(result["traversed_path"]))
        self.assertEqual(result["sources"][0]["lines"], "1-2")  # stored rows 0-1, reported 1-based

    def test_prompt_lines_are_one_based(self):
        alpha, beta, gamma, g = self.simple_graph()
        _, prompt = self.ask(g, [alpha, gamma])
        self.assertIn("Symbol: alpha\nLines: 1-2\nCode:", prompt)
        self.assertIn("Symbol: gamma\nLines: 1-2\nCode:", section(prompt, "semantically_related"))

    def test_missing_lines_are_reported_honestly(self):
        self.assertEqual(engine.line_range({}), "None-None")
        self.assertEqual(engine.line_range({"start_line": 4, "end_line": None}), "None-None")
        self.assertEqual(engine.line_range({"start_line": 0, "end_line": 0}), "1-1")

    def test_fallback_cites_only_verified_hits_whose_code_is_in_the_prompt(self):
        alpha, beta, gamma, g = self.simple_graph()
        unknown = entity("ghost", "GHOST_BODY", file="ghost.py")  # in Chroma, not in the graph
        with mock.patch.object(g, "bfs", return_value=None):
            result, prompt = self.ask(g, [gamma, unknown])
        self.assertIn("GHOST_BODY", prompt)
        self.assertEqual(result["traversed_path"], ["gamma"])
        self.assertEqual(result["sources"], [{"symbol": "gamma", "file": "other.py", "lines": "1-2", "hydrated": "full_code"}])

    def test_fallback_does_not_cite_hits_dropped_by_the_budget(self):
        big = entity("big", "x" * 3000)
        g = make_graph([big])
        with mock.patch.object(g, "bfs", return_value=None), mock.patch.object(config, "RAG_CONTEXT_CHAR_BUDGET", 150):
            result, _ = self.ask(g, [big])
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["traversed_path"], [])

    def test_empty_llm_answer_raises(self):
        alpha, _, _, g = self.simple_graph()
        for blank in (None, "", "   \n"):
            self.llm.answer = blank
            with self.assertRaises(LLMEmptyResponse):
                self.ask(g, [alpha])

    def test_question_direction_table(self):
        forward = ["how does alpha work", "trace alpha", "show the call flow of alpha", "what does alpha depend on",
                   "explain alpha", "what is the execution flow when who calls alpha", "how does who calls work"]
        reverse = ["who calls alpha", "what calls alpha?", "which functions call alpha", "callers of alpha",
                   "where is alpha used", "what inherits from Base", "subclasses of Base", "alpha is called by what",
                   "uses of alpha", "usages of alpha", "impact of changing alpha", "what is affected by alpha",
                   "what depends on alpha", "dependents of alpha"]
        for q in forward:
            self.assertEqual(engine.question_direction(q), "out", q)
        for q in reverse:
            self.assertEqual(engine.question_direction(q), "in", q)


if __name__ == "__main__":
    import unittest
    unittest.main()
