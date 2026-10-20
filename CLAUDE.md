# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

RepoGraph clones a GitHub repo, parses its Python files into a code graph (functions, classes, modules, calls/inherits/imports edges), embeds the code in a vector store, and answers questions about the repo with Graph-RAG. It is exposed three ways: a FastAPI backend (`app/main.py`), an MCP stdio server (`app/mcp_server.py`), and a React frontend (`frontend/`). Only Python source is parsed. There are no tests and no lint config on the backend.

## Commands

Run all backend commands from the repo root (imports are `app.*`). Use the existing `venv/`.

```
pip install -r requirements.txt
uvicorn app.main:app --reload          # API on :8000
python -m app.mcp_server               # MCP server over stdio

cd frontend
npm install
npm run dev                            # Vite on :5173 (CORS only allows 5173/5174)
npm run lint
npm run build
```

Required environment (`.env`, loaded by `app/config.py`):
- `GITHUB_TOKEN`: importing `app.config` raises `ValueError` without it, so nothing starts.
- A Gemini API key for `genai.Client()` (it reads it from the environment; `LLM` calls fail without it).

## Architecture

Ingest flow (`POST /repos/clone` or `/repos/{owner}/{repo}/index`):
1. `github/sync.py` `clone_repo` clones into `data/repositories/{owner}/{repo}` and raises `"Repo already exists"` if present. `main.py` catches that string and reuses the existing checkout.
2. `parser/pipeline.py` `process_repo` globs `*.py`, parses each with tree-sitter (`parser/python_parser.py`), and runs `parser/extractor.py` to produce entity dicts and relationship dicts.
3. Entities become nodes in a `RepoGraph` (`graph/store.py`, a `networkx.DiGraph` plus a `name_index`). Relationships are added only after all entities exist.
4. The same entities are embedded into ChromaDB (`graph/vector_store.py`).
5. `graph/registry.py` pickles the `RepoGraph` and caches it in an in-memory `REGISTRY`.

Key details that span files:
- **Node IDs** are `"{file_path}:{name}:{start_row}"`. Methods are named `Class.method`. Chroma document IDs reuse these (long entities get `_chunk_{i}` suffixes), and `rag/engine.py` maps vector hits back to graph nodes through `meta['id']` or `name_index`.
- **Edge targets are unresolved names** (e.g. `self.foo`, `mod.func`). `RepoGraph.add_relationship` resolves them with `resolve_node`, a heuristic that prefers same-file matches, drops test paths, and falls back to a leaf-name scan. Unresolved edges are silently dropped, so call-graph recall is limited by this resolver. Imports are the exception: they always create nodes (`external_module` for unknown targets).
- `RepoGraph.bfs` only follows `calls`, `inherits` and `defines` edges. `direction="out"` gives the call flow and `"in"` gives callers and subclasses.
- **Rag/engine.py** `answer_question`:
  - It runs a vector search, then `resolve_seed_node`, which blends lexical name matches (0.6) with semantic rank (0.4) and applies test-path and call-count adjustments.
  - It runs a BFS from the seed. Reverse-intent keywords ("who calls", "impact", etc.) switch the direction to `in`.
  - It picks a few nodes for full-code context and calls the LLM.
  - `/debug` in `main.py` mirrors the seed and BFS steps for inspection.
- **LLM layer**: `llm/interface.py` defines `LLMProvider`, `llm/factory.py` returns the provider, and `llm/gemini_provider.py` is the only implementation (retries `ServerError` 3 times). To add a provider, implement the interface and change the factory.
- Graph pickles are stored as `data/graphs/{owner}_{repo}.pickle`, and Chroma collections are named `{owner}.{repo}`. Changing `RepoGraph` fields breaks previously pickled graphs, so re-index after such changes.
- `vector_store.py` creates the Chroma client and loads the `all-MiniLM-L6-v2` SentenceTransformer at import time. Importing it is slow and downloads the model on first use. Re-indexing upserts the current entities and deletes stale IDs.
- `/repos/{owner}/{repo}/graph` returns ReactFlow-shaped nodes and edges with a server-side `spring_layout`. The frontend (see below) consumes it and re-lays it out client-side; the payload has no edge types, file paths or line numbers. `?layout=false` skips the `spring_layout` (fastapi, 8k nodes: ~99s -> 0.4s) and returns a deterministic spiral seed with the identical response shape; the default is unchanged.

`data/` (repositories, graphs, chromadb) is local runtime state. `.gitignore` excludes `repositories/` and `.env`.

## Frontend (`frontend/`)

Vite + React 19 + TypeScript, Tailwind 4, TanStack Query (server state), Zustand (UI state), React Router, zod, vitest. Roadmap and phase status: `docs/frontend_roadmap.md`.

```
npm run dev        # Vite; /api/* is proxied to http://127.0.0.1:8000 (same origin, so no CORS)
npm test           # vitest, offline (uses real backend responses captured in src/api/__fixtures__)
npm run lint && npm run build   # build runs tsc first
RG_LIVE=1 RG_BASE=http://localhost:5175 npm test   # live contract tests; needs backend + dev server running
```

- **API layer (`src/api/`)**: every response is validated with zod (`schemas.ts`); failures are `ApiError` with a `kind`. `normalize.ts` fixes backend quirks: absolute Windows paths, 0-based lines, nested Chroma lists, the `"class"` node-type heuristic, malformed clone URLs (the backend 500s on them). `/debug` answers 200 `{error}` when a repo is not indexed; `getRepoStatus` turns that into `ApiError('backend')` and `openRepo` (`workflow.ts`) uses it as the "already indexed?" probe.
- **Clone/index are one blocking request** with no progress API; `openRepo` recovers from a dropped connection by polling `/debug`.
- **Graph (`src/graph/`, `components/graph/SigmaGraph.tsx`)**: sigma 4 (WebGL2) + graphology. `buildGraph` merges the duplicate path-only module nodes, infers edge types (the API only flags `calls`) and parses file/line from node ids. ForceAtlas2 runs in a worker; the server's positions are only a seed.
- **Do not use sigma `nodeReducer`/`edgeReducer` or `when:`/value functions in `styles`.** Sigma 4 treats them as opaque and re-evaluates every node and edge on each pan/zoom state change (30k nodes: ~9 fps, vs ~120 fps with declarative styles). Keep styles to `attribute` bindings and `whenState` rules, and push filters/selection in with `setNodesState`/`setEdgesState` (`src/graph/sigmaState.ts`).
- Stock sigma 4.0.3 logs `GL_INVALID_OPERATION ... missing fragment shader outputs` on every draw (ANGLE/D3D11); it is upstream, rendering and picking are unaffected.
- **Chat (`src/hooks/useChat.ts`, `src/store/useChat.ts`, `components/agent/`)**: one in-memory thread per `owner/repo`. `useAskQuestion` callbacks are hook-level on purpose: they still run if the panel unmounted (the user switched repo mid-request), so the answer lands in the thread it was asked in. `/ask` returns `{answer}` only (no `sources`) when nothing was retrieved. `sources` lines up index-for-index with `traversed_path`; `createSymbolIndex` (`src/graph/model.ts`) maps each source back to a graph node by file + name + line so answers can focus/highlight the graph (`useGraphUi.highlight`). Answers render through react-markdown without `rehype-raw` (raw HTML from the model must stay inert; there are tests), loaded lazily via `markdownLoader.ts`.
- **Vite dev gotcha**: dependencies reached only through lazy chunks must be in `optimizeDeps.include` (`vite.config.ts`). Otherwise the dev server discovers them late, re-optimizes and force-reloads the page, wiping in-memory state such as the conversation.
- Layout: the app shell is `h-screen` with `min-h-0` down the flex chain so the chat list scrolls inside its panel; `min-h-screen` lets a long answer stretch the whole page.
- **Search (`GraphOverlays.tsx`)**: name matches are local and instant (`createSearch`); "Related by meaning" comes from the backend's `/search` (Chroma embeddings), debounced 350 ms and only for 3+ characters, then mapped to graph nodes with `mergeSearchResults` (unresolvable hits are dropped). Result rows react to `mousemove`, not `mouseenter`, so a resting pointer cannot override keyboard selection when the list changes underneath it.
- **Call-chain tracing**: `traceFrom` (`src/graph/model.ts`) mirrors the backend's `RepoGraph.bfs`; a live test (`src/graph/liveGraph.test.ts`, `RG_LIVE=1`) checks it against `/debug?question=` and checks direct callers/callees against `/query`. The Inspector's "Trace call chain" follows `calls` edges only, up to 4 levels and 60 nodes, and highlights the result via `useGraphUi.highlight(ids, kinds, note)`.
- **Responsive**: below `lg` (1024px) the graph and chat are tabs (`useLayout`); both stay mounted. A hidden tab is `display:none`, so `SigmaGraph` only creates/resizes sigma while its container has a size and sets `allowInvalidContainer`. The inspector is a bottom sheet below `sm`, filters collapse behind a button below `md`, and inputs are 16px on small screens (iOS zooms the page on focus otherwise).
- **`/ask` failures**: the backend does not catch LLM errors, so a quota/outage is a bare `500 Internal Server Error`; `askQuestion` rewrites that into a readable message. The free Gemini tier is ~20 requests/day (`429 RESOURCE_EXHAUSTED`): do not loop real `/ask` calls in tests, mock them with `src/api/__fixtures__/ask.json`.
