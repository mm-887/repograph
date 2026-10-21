import os
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("GITHUB_TOKEN")
if not TOKEN:
    raise ValueError("GITHUB_TOKEN not found in environment variables")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOS_DIR = os.path.join(PROJECT_ROOT, "data", "repositories")
GRAPHS_DIR = os.path.join(PROJECT_ROOT, "data", "graphs")
os.makedirs(GRAPHS_DIR, exist_ok=True)
CHROMA_DIR = os.path.join(PROJECT_ROOT, "data", "chromadb")
TMP_DIR = os.path.join(PROJECT_ROOT, "data", "tmp")

# Indexing skips any single .py file larger than this many bytes (recorded in the index manifest).
INDEX_MAX_FILE_BYTES = int(os.getenv("INDEX_MAX_FILE_BYTES", "1048576"))

# /ask context limits, in characters (not tokens). The budget covers the relationship, code and related-hit sections of the prompt.
RAG_CONTEXT_CHAR_BUDGET = int(os.getenv("RAG_CONTEXT_CHAR_BUDGET", "24000"))
RAG_SNIPPET_CHAR_LIMIT = int(os.getenv("RAG_SNIPPET_CHAR_LIMIT", "8000"))
RAG_MAX_EXTRA_VECTOR_HITS = int(os.getenv("RAG_MAX_EXTRA_VECTOR_HITS", "3"))