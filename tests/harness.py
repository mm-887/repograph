"""Shared test harness. Import this module before anything from `app`.

It neutralizes the backend's import-time side effects (GITHUB_TOKEN check, .env loading, Chroma client and
embedding model) and gives each test isolated storage, a fake LLM and guards against real Git/Gemini calls.
"""
import os
import sys
import tempfile
import types
import unittest
import hashlib
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["GITHUB_TOKEN"] = "test-token"


class FakeVectorStore(types.ModuleType):
    """Stands in for app.graph.vector_store so chromadb and the embedding model are never loaded."""

    def __init__(self):
        super().__init__("app.graph.vector_store")
        self.search_result = None
        self.index_calls = []
        self.search_calls = []

    def reset(self):
        self.search_result = None
        self.index_calls = []
        self.search_calls = []

    def index_entities(self, owner, repo_name, entities, batch_size=5000):
        self.index_calls.append((owner, repo_name, list(entities)))
        return {"documents": len(entities), "stale_deleted": 0}

    def search(self, owner, repo_name, query, n_results=5):
        self.search_calls.append((owner, repo_name, query, n_results))
        return self.search_result

    def embedding_func(self, texts):
        out = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            out.append(np.frombuffer(digest, dtype=np.uint8).astype(float) / 255.0)
        return out


FAKE_VECTOR_STORE = FakeVectorStore()
sys.modules["app.graph.vector_store"] = FAKE_VECTOR_STORE

with mock.patch("dotenv.load_dotenv"):
    from app import config  # noqa: E402

from app.graph import registry  # noqa: E402
from app.llm.interface import LLMProvider  # noqa: E402

REAL_DATA_DIR = os.path.join(config.PROJECT_ROOT, "data")


class FakeLLM(LLMProvider):
    def __init__(self, answer="fake answer"):
        self.answer = answer
        self.calls = []

    def generate_response(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return self.answer


def chroma_result(entities):
    """Chroma-shaped query result (nested lists) for the given entity dicts."""
    return {
        "ids": [[e["id"] for e in entities]],
        "documents": [[e.get("code", "") for e in entities]],
        "metadatas": [[{k: v for k, v in e.items() if k != "code"} for e in entities]],
        "distances": [[0.1 * i for i in range(len(entities))]],
    }


def snapshot_real_data():
    """Names, sizes and mtimes of the real data/ contents the backend touches."""
    snap = {}
    graphs = os.path.join(REAL_DATA_DIR, "graphs")
    if os.path.isdir(graphs):
        for name in sorted(os.listdir(graphs)):
            st = os.stat(os.path.join(graphs, name))
            snap[f"graphs/{name}"] = (st.st_size, st.st_mtime_ns)
    repos = os.path.join(REAL_DATA_DIR, "repositories")
    if os.path.isdir(repos):
        for owner in sorted(os.listdir(repos)):
            owner_dir = os.path.join(repos, owner)
            if os.path.isdir(owner_dir):
                for name in sorted(os.listdir(owner_dir)):
                    snap[f"repositories/{owner}/{name}"] = os.stat(os.path.join(owner_dir, name)).st_mtime_ns
    tmp_clones = os.path.join(REAL_DATA_DIR, "tmp")
    if os.path.isdir(tmp_clones):
        for name in sorted(os.listdir(tmp_clones)):
            snap[f"tmp/{name}"] = os.stat(os.path.join(tmp_clones, name)).st_mtime_ns
    chroma = os.path.join(REAL_DATA_DIR, "chromadb")
    if os.path.isdir(chroma):
        for name in sorted(os.listdir(chroma)):
            st = os.stat(os.path.join(chroma, name))
            snap[f"chromadb/{name}"] = (st.st_size, st.st_mtime_ns)
    return snap


class IsolatedTestCase(unittest.TestCase):
    """Per-test temp storage, fake LLM, cleared registry, and guards against real Git and Gemini."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repos_dir = os.path.join(self.tmp, "repositories")
        self.graphs_dir = os.path.join(self.tmp, "graphs")
        self.chroma_dir = os.path.join(self.tmp, "chromadb")
        self.tmp_dir = os.path.join(self.tmp, "tmp")
        for d in (self.repos_dir, self.graphs_dir, self.chroma_dir):
            os.makedirs(d)

        for attr, value in (("REPOS_DIR", self.repos_dir), ("GRAPHS_DIR", self.graphs_dir), ("CHROMA_DIR", self.chroma_dir), ("TMP_DIR", self.tmp_dir)):
            patcher = mock.patch.object(config, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        # TestClient sends Host: testserver.
        hosts_patch = mock.patch.object(config, "ALLOWED_HOSTS", list(config.ALLOWED_HOSTS) + ["testserver"])
        hosts_patch.start()
        self.addCleanup(hosts_patch.stop)

        registry.REGISTRY.clear()
        registry._SIGNATURES.clear()
        self.addCleanup(registry.REGISTRY.clear)
        self.addCleanup(registry._SIGNATURES.clear)
        FAKE_VECTOR_STORE.reset()
        self.addCleanup(FAKE_VECTOR_STORE.reset)

        def forbid(name):
            def _raise(*args, **kwargs):
                raise AssertionError(f"{name} must not be called from tests")
            return _raise

        self.git_guard = mock.patch("git.Repo.clone_from", side_effect=forbid("git clone"))
        self.gemini_guard = mock.patch("google.genai.Client", side_effect=forbid("genai.Client"))
        self.git_guard.start()
        self.gemini_guard.start()
        self.addCleanup(self.git_guard.stop)
        self.addCleanup(self.gemini_guard.stop)

        self.llm = FakeLLM()
        llm_patch = mock.patch("app.rag.engine.get_llm_provider", return_value=self.llm)
        llm_patch.start()
        self.addCleanup(llm_patch.stop)

    def write_repo(self, owner, repo_name, files):
        """Create a fixture checkout under the temp REPOS_DIR. `files` maps relative path -> source."""
        root = os.path.join(self.repos_dir, owner, repo_name)
        for rel, source in files.items():
            path = os.path.join(root, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
        return root

    def make_checkout(self, owner, repo_name, files):
        """Like write_repo, plus the .git/HEAD that marks a folder as a real checkout."""
        root = self.write_repo(owner, repo_name, files)
        os.makedirs(os.path.join(root, ".git"), exist_ok=True)
        with open(os.path.join(root, ".git", "HEAD"), "w") as f:
            f.write("ref: refs/heads/main\n")
        return root


SAMPLE_FILES = {
    "a.py": (
        "import os\n"
        "\n"
        "def helper():\n"
        "    return 1\n"
        "\n"
        "class Base:\n"
        "    def run(self):\n"
        "        return helper()\n"
        "\n"
        "class Child(Base):\n"
        "    def go(self):\n"
        "        return self.run()\n"
    ),
    "b.py": (
        "from a import helper\n"
        "\n"
        "def main():\n"
        "    return helper()\n"
    ),
}
