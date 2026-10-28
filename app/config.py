import os
from dotenv import load_dotenv

load_dotenv()

# Optional and currently unused: only public repositories can be cloned (private-clone support is not implemented).
TOKEN = os.getenv("GITHUB_TOKEN")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOS_DIR = os.path.join(PROJECT_ROOT, "data", "repositories")
GRAPHS_DIR = os.path.join(PROJECT_ROOT, "data", "graphs")
os.makedirs(GRAPHS_DIR, exist_ok=True)
CHROMA_DIR = os.path.join(PROJECT_ROOT, "data", "chromadb")
TMP_DIR = os.path.join(PROJECT_ROOT, "data", "tmp")

# Indexing skips any single .py file larger than this many bytes (recorded in the index manifest).
INDEX_MAX_FILE_BYTES = int(os.getenv("INDEX_MAX_FILE_BYTES", "1048576"))

SOURCE_MAX_BYTES = int(os.getenv("SOURCE_MAX_BYTES", "1048576"))

# /ask context limits, in characters (not tokens). The budget covers the relationship, code and related-hit sections of the prompt.
RAG_CONTEXT_CHAR_BUDGET = int(os.getenv("RAG_CONTEXT_CHAR_BUDGET", "24000"))
RAG_SNIPPET_CHAR_LIMIT = int(os.getenv("RAG_SNIPPET_CHAR_LIMIT", "8000"))
RAG_MAX_EXTRA_VECTOR_HITS = int(os.getenv("RAG_MAX_EXTRA_VECTOR_HITS", "3"))

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")


def _csv(name, default):
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


# Input bounds, in characters. Rejected with a 400 before any search or LLM call.
MAX_QUESTION_CHARS = int(os.getenv("MAX_QUESTION_CHARS", "2000"))  # /ask, /debug, /search text
MAX_SYMBOL_CHARS = int(os.getenv("MAX_SYMBOL_CHARS", "300"))  # /query function_name
MCP_MAX_SEARCH_RESULTS = int(os.getenv("MCP_MAX_SEARCH_RESULTS", "20"))

# Indexing workload caps, checked before anything is parsed or stored (HTTP 413).
INDEX_MAX_FILES = int(os.getenv("INDEX_MAX_FILES", "20000"))
INDEX_MAX_TOTAL_BYTES = int(os.getenv("INDEX_MAX_TOTAL_BYTES", str(100 * 1024 * 1024)))

# Request-forgery protection. A POST with an Origin outside ALLOWED_ORIGINS gets 403; a Host outside ALLOWED_HOSTS gets 400
# (DNS rebinding). Requests without an Origin header (curl, scripts) are allowed.
ALLOWED_ORIGINS = _csv(
    "ALLOWED_ORIGINS",
    ",".join(f"http://{h}:{p}" for p in (5173, 5174, 5175) for h in ("localhost", "127.0.0.1")),
)
ALLOWED_HOSTS = _csv("ALLOWED_HOSTS", "localhost,127.0.0.1,::1")