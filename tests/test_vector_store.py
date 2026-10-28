import harness
import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

from app import config

VECTOR_STORE_PATH = os.path.join(config.PROJECT_ROOT, "app", "graph", "vector_store.py")


class FakeCollection:
    def __init__(self, existing_ids=(), fail_upsert_on=None):
        self.ids = set(existing_ids)
        self.calls = []
        self.fail_upsert_on = fail_upsert_on
        self.upserts = 0
        self.metadatas = []

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return {"ids": sorted(self.ids)}

    def upsert(self, ids, documents, metadatas):
        self.upserts += 1
        if self.fail_upsert_on == self.upserts:
            raise RuntimeError("chroma down")
        assert len(ids) == len(set(ids)), "duplicate ids in one batch"
        self.calls.append(("upsert", list(ids)))
        self.metadatas.extend(metadatas)
        self.ids.update(ids)

    def delete(self, ids):
        self.calls.append(("delete", list(ids)))
        self.ids.difference_update(ids)


def load_real_vector_store(collection):
    """Execute the real app/graph/vector_store.py with chromadb and the embedding model stubbed out."""
    client = mock.Mock()
    client.get_or_create_collection.return_value = collection
    chromadb = types.ModuleType("chromadb")
    chromadb.PersistentClient = mock.Mock(return_value=client)
    utils = types.ModuleType("chromadb.utils")
    ef = types.ModuleType("chromadb.utils.embedding_functions")
    ef.SentenceTransformerEmbeddingFunction = mock.Mock(side_effect=AssertionError("embedding model must not load"))
    utils.embedding_functions = ef
    chromadb.utils = utils
    stubs = {"chromadb": chromadb, "chromadb.utils": utils, "chromadb.utils.embedding_functions": ef}
    # The embedding function is constructed at import time; replace it with a harmless stand-in.
    ef.SentenceTransformerEmbeddingFunction = mock.Mock(return_value=object())
    spec = importlib.util.spec_from_file_location("real_vector_store_under_test", VECTOR_STORE_PATH)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, stubs), mock.patch("os.makedirs"):
        spec.loader.exec_module(module)
    return module


def entity(name, code="def f():\n    pass\n", type_="function_definition"):
    return {"id": f"x.py:{name}:0", "name": name, "type": type_, "file": "x.py", "start_line": 0, "end_line": 1, "code": code}


class VectorStoreTests(unittest.TestCase):
    def test_loader_does_not_import_real_chromadb(self):
        load_real_vector_store(FakeCollection())
        self.assertNotIn("sentence_transformers", sys.modules)

    def test_upserts_then_deletes_stale_ids(self):
        col = FakeCollection(existing_ids=["x.py:gone:0", "x.py:keep:0"])
        vs = load_real_vector_store(col)
        result = vs.index_entities("o", "r", [entity("keep"), entity("new")])
        kinds = [c[0] for c in col.calls]
        self.assertEqual(kinds, ["get", "upsert", "delete"])
        self.assertEqual(col.calls[2][1], ["x.py:gone:0"])
        self.assertEqual(result, {"documents": 2, "stale_deleted": 1})
        self.assertEqual(col.ids, {"x.py:keep:0", "x.py:new:0"})

    def test_metadata_is_scalar_only_and_leaves_metrics_out(self):
        col = FakeCollection()
        vs = load_real_vector_store(col)
        item = entity("scored")
        item["metrics"] = {"complexity": 3, "tokens": 12, "loc": 2}
        vs.index_entities("o", "r", [item])
        self.assertEqual(len(col.metadatas), 1)
        metadata = col.metadatas[0]
        self.assertNotIn("metrics", metadata)
        self.assertNotIn("code", metadata)
        self.assertTrue(all(isinstance(v, (str, int, float, bool)) for v in metadata.values()))

    def test_existing_ids_fetched_without_documents_or_metadata(self):
        col = FakeCollection()
        vs = load_real_vector_store(col)
        vs.index_entities("o", "r", [entity("a")])
        self.assertEqual(col.calls[0], ("get", {"include": []}))

    def test_failed_upsert_batch_does_not_delete_stale_ids(self):
        col = FakeCollection(existing_ids=["x.py:gone:0"], fail_upsert_on=2)
        vs = load_real_vector_store(col)
        with self.assertRaises(RuntimeError):
            vs.index_entities("o", "r", [entity("a"), entity("b"), entity("c")], batch_size=1)
        self.assertNotIn("delete", [c[0] for c in col.calls])
        self.assertIn("x.py:gone:0", col.ids)

    def test_rerun_after_failure_repairs_collection(self):
        col = FakeCollection(existing_ids=["x.py:gone:0"], fail_upsert_on=2)
        vs = load_real_vector_store(col)
        with self.assertRaises(RuntimeError):
            vs.index_entities("o", "r", [entity("a"), entity("b")], batch_size=1)
        col.fail_upsert_on = None
        vs.index_entities("o", "r", [entity("a"), entity("b")], batch_size=1)
        self.assertEqual(col.ids, {"x.py:a:0", "x.py:b:0"})

    def test_stale_set_is_computed_before_first_write(self):
        col = FakeCollection(existing_ids=["x.py:gone:0"])
        order = []
        original_get, original_upsert = col.get, col.upsert
        col.get = lambda **kw: (order.append("get"), original_get(**kw))[1]
        col.upsert = lambda **kw: (order.append("upsert"), original_upsert(**kw))[1]
        vs = load_real_vector_store(col)
        vs.index_entities("o", "r", [entity("a")])
        self.assertEqual(order[0], "get")

    def test_long_entities_get_chunk_ids(self):
        col = FakeCollection()
        vs = load_real_vector_store(col)
        result = vs.index_entities("o", "r", [entity("big", code="x = 1\n" * 1000)])
        upserted = [c[1] for c in col.calls if c[0] == "upsert"][0]
        self.assertTrue(all(i.startswith("x.py:big:0_chunk_") for i in upserted))
        self.assertGreater(result["documents"], 1)

    def test_duplicate_entity_ids_are_deduplicated(self):
        col = FakeCollection()
        vs = load_real_vector_store(col)
        result = vs.index_entities("o", "r", [entity("a"), entity("a")])
        self.assertEqual(result["documents"], 1)

    def test_stale_deletes_are_batched(self):
        col = FakeCollection(existing_ids=[f"old{i}" for i in range(5)])
        vs = load_real_vector_store(col)
        vs.index_entities("o", "r", [entity("a")], batch_size=2)
        deletes = [c for c in col.calls if c[0] == "delete"]
        self.assertEqual([len(d[1]) for d in deletes], [2, 2, 1])


if __name__ == "__main__":
    unittest.main()
