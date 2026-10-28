# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

RepoGraph clones a GitHub repo, parses its Python files into a code graph (functions, classes, modules, calls/inherits/imports edges), embeds the code in a vector store, and answers questions about the repo with Graph-RAG. It is exposed three ways: a FastAPI backend (`app/main.py`), an MCP stdio server (`app/mcp_server.py`), and a React frontend (`frontend/`). Only Python source is parsed. There is no lint config on the backend. Backend tests live in `tests/` (unittest; run `venv/Scripts/python -m unittest discover -s tests -v` from the repo root). Import `harness` first in every test module: it fakes `app.graph.vector_store`, redirects storage to temp dirs and blocks real Git/Gemini calls.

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

- `GITHUB_TOKEN`: optional and currently unused (only public repositories can be cloned).
- A Gemini API key for `genai.Client()` (it reads it from the environment; `LLM` calls fail without it).

## Architecture

Ingest flow (`POST /repos/clone` or `/repos/{owner}/{repo}/index`):

1. `github/repo_ref.py` validates every owner/repo (`parse_repo_url` for URLs, `validate_repo_id` for path params; `InvalidRepoError` becomes a 400 with a string detail; every route and `process_repo` use it, and `registry._get_graph_path` too). `github/repo_lock.py` `repo_operation` is a non-blocking, case-insensitive per-repo in-memory lock held across clone, index and store on `/clone` and `/index`; a conflict raises `RepoBusy` (409). It only coordinates threads of one process (not multiple workers or the MCP server). Read routes take no lock. `github/sync.py` `clone_repo` clones into `data/tmp/` and renames to `data/repositories/{owner}/{repo}` only on success. It raises typed errors: `RepoAlreadyExists` (valid checkout with `.git/HEAD`; `main.py` reuses and re-indexes it), `SuspiciousCheckout` (folder without `.git/HEAD`; 409, never deleted) and `CloneFailed` (500, sanitized message).
2. `parser/pipeline.py` `build_graph` walks the checkout with a pruning `os.walk` (skips `.git`, venvs, `site-packages`, `node_modules`, `__pycache__` etc. at any depth and `build`/`dist` at the root), parses each `*.py` with tree-sitter (`parser/python_parser.py`) and runs `parser/extractor.py` to produce entity dicts and relationship dicts. A file over `INDEX_MAX_FILE_BYTES` (1 MB), a symlink leaving the checkout, or a file whose parse/extraction raises is skipped (reason code, logged, listed in the manifest) instead of aborting the index. In the same traversal `parser/metrics.py` `MetricsTracker` attaches `metrics` (`complexity`, `tokens`, `loc`) to every entity, and the module entity also gets `total_complexity`, `max_complexity` and `imports`.
3. Entities become nodes in a `RepoGraph` (`graph/store.py`, a `networkx.DiGraph` plus a `name_index`). Relationships are linked only after all entities exist, by `graph/resolver.py` `link` (see "Edge targets" below).
4. The same entities are embedded into ChromaDB (`graph/vector_store.py`).
5. `graph/registry.py` pickles the `RepoGraph` (temp file + `os.replace`, so readers never see a partial pickle) and caches it in an in-memory `REGISTRY`. `get_graph` reloads when the pickle's (mtime, size) changed (so the MCP server sees a re-index by uvicorn); a corrupt replacement is logged and the cached graph keeps being served.
6. `pipeline.index_repo` orchestrates 2-5 and writes `data/graphs/{owner}_{repo}.manifest.json` (`graph/manifest.py`): state `indexing` before any store is touched, `complete` after vectors and pickle both succeeded, with commit SHA of the local checkout, `GRAPH_SCHEMA_VERSION`, counts and skipped files. `POST /repos/{owner}/{repo}/index` refreshes by default (`refresh=true`; `?refresh=false` reprocesses the local checkout without touching git), and it is the only path that touches git after the clone (`/clone` reuse and the MCP server never do): under the repo lock `github/sync.py` `refresh_checkout` refuses (409) a wrong `origin` or modified tracked files, fetches `origin HEAD` (shallow if the checkout is shallow) and `reset --hard`s to it when it differs, then indexes; if indexing fails the checkout is rolled back to the previous SHA. The `/index` response always carries `commit_sha` and, unless `refresh=false`, `refresh: {previous, current, changed}`; the manifest records `refreshed_from`. `manifest.index_status` reports `legacy` (no manifest), `incomplete`, `schema_mismatch`, `graph_mismatch` or `consistent`; `/debug` returns it as `index` and non-consistent loads are logged.

Limits and request forgery (`config.py`, all env-overridable): `/ask`, `/debug`, `/search` text is capped at `MAX_QUESTION_CHARS` (2000) and `/query` names at `MAX_SYMBOL_CHARS` (300), rejected with a 400 string detail before any search or LLM call (empty `/ask`, `/search`, `/query` input too; `/debug` may be empty). MCP `limit` is clamped to `MCP_MAX_SEARCH_RESULTS` (20) and its tools return `{error}` for bad text. `pipeline.check_workload` raises `IndexLimitExceeded` (413) before parsing when the checkout has more than `INDEX_MAX_FILES` (20000) Python files or `INDEX_MAX_TOTAL_BYTES` (100 MB); nothing is stored. Clones are shallow (`depth=1`). A middleware in `main.py` answers 400 for a Host outside `ALLOWED_HOSTS` and 403 for a mutating request whose `Origin` is outside `ALLOWED_ORIGINS` (no Origin is allowed, so curl and MCP work); CORS uses the same origin list. There is no authentication or rate limiting: the backend is for trusted local use.

Key details that span files:

- **Node IDs** are `"{file_path}:{name}:{start_row}"`, where `name` is the qualified name: `Class.method`, `outer.inner`, `Class.method.inner`, `Outer.Inner.method`. Chroma document IDs reuse these (long entities get `_chunk_{i}` suffixes), and `rag/engine.py` maps vector hits back to graph nodes through `meta['id']` or `name_index`.
- **Edge targets are unresolved names** (e.g. `self.foo`, `super().save`, `mod.func`) until `graph/resolver.py` `link` binds them with dict lookups (no scans over graph nodes). It never guesses by leaf name: a bare name goes through enclosing function scopes, then the module's definitions and imports (re-exports through `__init__`, relative imports and `from m import *` included); `self.m`/`cls.m` use the class MRO; `super().m` uses the MRO without the class itself (no self-loop; an external base gives no edge); `Class.m`, `mod.f` and aliased forms walk modules, classes and members. Receivers of unknown type (`obj.m()`, `self.attr.m()`, `requests.get()`) are dropped, so call-graph recall is limited by the lack of type inference. Symbol lookups from `/query` and the MCP server go through `RepoGraph.find_symbols`.
- **Edges**: one `DiGraph` edge per node pair; `type` is the highest-priority relationship (`calls` > `inherits` > `defines` > `imports`) and `kinds` lists all of them. `defines` goes from the direct parent scope (module -> top-level definition, class -> method or nested class, function -> nested function). Module-level calls belong to the module entity. Imports always start at the module entity and carry the imported `names`; internal imports point at the repository module or entity, unknown modules become `external_module` nodes named by their dotted path, and an unresolvable relative import creates nothing.
- `RepoGraph.bfs` only follows `calls`, `inherits` and `defines` edges. `direction="out"` gives the call flow and `"in"` gives callers and subclasses. `get_callers`/`get_callees` (used by `/query` and the `/ask` fallback) follow `calls` edges only.
- **Rag/engine.py** `answer_question`:
  - It runs a vector search (5 results), collapses chunks of the same entity (`collapse_vector_hits`), then `resolve_seed_node` blends lexical name matches (0.6, ignoring short/common tokens and scaled down for ambiguous names) with the best semantic rank (0.4) and applies test-path (`is_test_path`, relative to the checkout: `test`/`tests` dirs, `test_*.py`, `*_test.py`, `conftest.py`) and call-count adjustments.
  - It runs a BFS from the seed. `question_direction` (shared with `/debug`) switches the direction to `in` for reverse-intent questions ("who calls", "impact", "uses of", "what depends on", etc.); "how does", "trace" and "call flow" force `out`.
  - It picks a few nodes for full-code context, adds up to `RAG_MAX_EXTRA_VECTOR_HITS` vector hits outside the traversal in a `<semantically_related>` prompt section (prompt-only: not in `sources`/`traversed_path`), and calls the LLM. `ContextBuilder` keeps relationships, code and related hits under `RAG_CONTEXT_CHAR_BUDGET` (24000 chars, `config.py`). Code over `RAG_SNIPPET_CHAR_LIMIT` is cut with a `[truncated: ...]` marker, and an oversized module is replaced by an outline.
  - `sources[].lines` and the `Lines:` rows in the prompt are 1-based (`line_range`; `None-None` when unknown). Node ids, stored graph rows and `/search` metadata stay 0-based tree-sitter rows. With no traversal (no seed or no graph) a vector hit is cited in `sources`/`traversed_path` only if it maps to a graph node and its code is in the prompt.
  - An empty model answer raises `LLMEmptyResponse`.
  - `/debug` in `main.py` mirrors the seed and BFS steps for inspection.
  - `/query` resolves names with `RepoGraph.find_symbols` (node id, exact name, dotted suffix): 404 for none, 409 with a string detail listing candidates (repo-relative paths) for several. The MCP trace/callers tools return `{error, candidates}`.
- **LLM layer**: `llm/interface.py` defines `LLMProvider`, `llm/factory.py` returns the provider, and `llm/gemini_provider.py` is the only implementation; the factory keeps one provider (one Gemini client) per process and the model comes from `GEMINI_MODEL` (`config.py`). Providers raise `LLMError` subclasses (`LLMQuotaExceeded`, `LLMUnavailable`, `LLMEmptyResponse`, `LLMNotConfigured`) with safe messages; `main.py` maps quota to 429 and the rest to 500 with a string detail (never 502-504). Gemini retries only `ServerError`/transport errors (3 attempts), never quota or auth errors. To add a provider, implement the interface and change the factory.
- Graph pickles are stored as `data/graphs/{owner}_{repo}.pickle`, and Chroma collections are named `{owner}.{repo}`. Changing `RepoGraph` fields breaks previously pickled graphs, so re-index after such changes.
- `vector_store.py` creates the Chroma client and loads the `all-MiniLM-L6-v2` SentenceTransformer at import time. Importing it is slow and downloads the model on first use. Re-indexing upserts the current entities and deletes stale IDs only after every upsert batch succeeded (a failed upsert leaves the manifest `indexing`; re-run `/index` to repair).
- `/repos/{owner}/{repo}/graph` returns ReactFlow-shaped nodes and edges with a server-side `spring_layout`. The frontend (see below) consumes it and re-lays it out client-side; each node's `data.type` is the stored type (`module`, `function_definition`, `class_definition`, `external_module`) and each edge has a `type` (calls/defines/inherits/imports; graphs pickled before schema version 2 are re-indexed to get the new structure) but the payload has no file paths or line numbers. `layout` defaults to false: the deterministic spiral seed is returned with the identical response shape and `?layout=true` opts in to the `spring_layout` (fastapi, 8k nodes: ~99s -> 0.4s without it).

- **Code exploration (H1)**: `GET /repos/{o}/{r}/source?path=` (`github/source_files.py`) returns `{path, language, content, lines, truncated}` for a repo-relative path read from the checkout: unsafe paths, `.git` and escapes are 400, a missing file or directory 404, a binary file 415, a file over `SOURCE_MAX_BYTES` (1 MiB) is cut at a line break with `truncated: true`. `GET /repos/{o}/{r}/node?id=` (`store.node_detail`; `find_symbols` so a name works, 404 for none and 409 when ambiguous) returns 1-based lines, repo-relative `file`, `metrics`, `imports` (`target`, `name`, `names`), `imported_by`, and calls-only `callers`/`callees`. `/graph` node `data` gains optional `file`, `end_line` (1-based) and `metrics`, omitted when unknown. Metrics are kept out of Chroma metadata (scalars only). `GRAPH_SCHEMA_VERSION` is 3: graphs indexed earlier have no metrics (`metrics` is null) and report `schema_mismatch` until re-indexed.

- **Directory tree (H3)**: `GET /repos/{o}/{r}/tree` (`graph/tree.py` `build_tree`) returns the indexed Python files as a nested `{name, path, type, node_id, metrics}` / `{..., rollup, children}` structure built from the stored module entities (repo-relative `/` paths, folders first; `node_id` is the graph node id; 404 for an unindexed repo, no lock). Zip ingestion is skipped by decision. The frontend `FileTree.tsx` ("Files" button in the graph top bar) lazily loads it, and a file click calls `useGraphUi.openFile` (select, focus, Code tab via `inspectorTab`) while a folder click highlights its files.

- **Clusters and files view (H4, frontend only)**: `graph/clusters.ts` groups nodes by folder (depth 1-3, `(root)`, `external`, long tail `other`) and recolours through one `updateEachNodeAttributes` batch; `graph/filesView.ts` builds a module-level graph (module ids reused, edge `weight` = aggregated cross-file edges, kind = strongest). `useGraphUi` holds `viewMode`, `colorMode`, `clusterDepth`, `hiddenClusters`, `pathFilter`; focusing or highlighting a function/class returns to the symbols view. `SigmaGraph` keeps one sigma per view mounted (hidden views defer colour/filter/focus work and stop their layout), because remounting a 47k-node sigma costs seconds. The view toggle is labelled "Modules" since the tree button is "Files".

`data/` (repositories, graphs, chromadb) is local runtime state. `.gitignore` excludes `repositories/` and `.env`.

## Frontend (`frontend/`)

Vite + React 19 + TypeScript, Tailwind 4, TanStack Query (server state), Zustand (UI state), React Router, zod, vitest. Roadmap and phase status: `docs/frontend_roadmap.md`.

```
npm run dev        # Vite; /api/* is proxied to http://127.0.0.1:8000 (same origin, so no CORS)
npm test           # vitest, offline (uses real backend responses captured in src/api/__fixtures__)
npm run lint && npm run build   # build runs tsc first
RG_LIVE=1 RG_BASE=http://localhost:5175 npm test   # live contract tests; needs backend + dev server running
```

- **API layer (`src/api/`)**: every response is validated with zod (`schemas.ts`); failures are `ApiError` with a `kind`. `normalize.ts` fixes backend quirks: absolute Windows paths, 0-based `/search` lines (`/ask` lines are already 1-based), nested Chroma lists, the `"class"` node-type heuristic, malformed clone URLs (the backend 500s on them). `/debug` answers 200 `{error}` when a repo is not indexed; `getRepoStatus` turns that into `ApiError('backend')` and `openRepo` (`workflow.ts`) uses it as the "already indexed?" probe.
- **Clone/index are one blocking request** with no progress API; `openRepo` recovers from a dropped connection by polling `/debug`.
- **Graph (`src/graph/`, `components/graph/SigmaGraph.tsx`)**: sigma 4 (WebGL2) + graphology. `buildGraph` merges the duplicate path-only module nodes (a no-op on graphs re-indexed with schema version 2, kept for old pickles), takes edge kinds from the API's `type` (falling back to inferring them from the endpoints when it is absent) and parses file/line from node ids. ForceAtlas2 runs in a worker; the server's positions are only a seed.
- **Do not use sigma `nodeReducer`/`edgeReducer` or `when:`/value functions in `styles`.** Sigma 4 treats them as opaque and re-evaluates every node and edge on each pan/zoom state change (30k nodes: ~9 fps, vs ~120 fps with declarative styles). Keep styles to `attribute` bindings and `whenState` rules, and push filters/selection in with `setNodesState`/`setEdgesState` (`src/graph/sigmaState.ts`).
- Stock sigma 4.0.3 logs `GL_INVALID_OPERATION ... missing fragment shader outputs` on every draw (ANGLE/D3D11); it is upstream, rendering and picking are unaffected.
- **Chat (`src/hooks/useChat.ts`, `src/store/useChat.ts`, `components/agent/`)**: one in-memory thread per `owner/repo`. `useAskQuestion` callbacks are hook-level on purpose: they still run if the panel unmounted (the user switched repo mid-request), so the answer lands in the thread it was asked in. `/ask` returns `{answer}` only (no `sources`) when nothing was retrieved. `sources` lines up index-for-index with `traversed_path`; `createSymbolIndex` (`src/graph/model.ts`) maps each source back to a graph node by file + name + line so answers can focus/highlight the graph (`useGraphUi.highlight`). Answers render through react-markdown without `rehype-raw` (raw HTML from the model must stay inert; there are tests), loaded lazily via `markdownLoader.ts`.
- **Vite dev gotcha**: dependencies reached only through lazy chunks must be in `optimizeDeps.include` (`vite.config.ts`). Otherwise the dev server discovers them late, re-optimizes and force-reloads the page, wiping in-memory state such as the conversation.
- Layout: the app shell is `h-screen` with `min-h-0` down the flex chain so the chat list scrolls inside its panel; `min-h-screen` lets a long answer stretch the whole page.
- **Search (`GraphOverlays.tsx`)**: name matches are local and instant (`createSearch`); "Related by meaning" comes from the backend's `/search` (Chroma embeddings), debounced 350 ms and only for 3+ characters, then mapped to graph nodes with `mergeSearchResults` (unresolvable hits are dropped). Result rows react to `mousemove`, not `mouseenter`, so a resting pointer cannot override keyboard selection when the list changes underneath it.
- **Code tab (H2, `components/graph/CodePanel.tsx`)**: the Inspector's Code tab reads `/source` (`useSource`) and `/node` (`useNodeDetail`), shows metrics (a graph without them says to re-index), imports with names and the node's highlighted lines in a plain-text view (no syntax highlighter installed; a window around the node above 3000 lines). `/graph` node `file`, `end_line` and `metrics` land in `NodeAttrs`. `createSearch` also matches module nodes by repo-relative path or directory.
- **Call-chain tracing**: `traceFrom` (`src/graph/model.ts`) mirrors the backend's `RepoGraph.bfs`; a live test (`src/graph/liveGraph.test.ts`, `RG_LIVE=1`) checks it against `/debug?question=` and checks direct callers/callees against `/query`. The Inspector's "Trace call chain" follows `calls` edges only, up to 4 levels and 60 nodes, and highlights the result via `useGraphUi.highlight(ids, kinds, note)`.
- **Responsive**: below `lg` (1024px) the graph and chat are tabs (`useLayout`); both stay mounted. A hidden tab is `display:none`, so `SigmaGraph` only creates/resizes sigma while its container has a size and sets `allowInvalidContainer`. The inspector is a bottom sheet below `sm`, filters collapse behind a button below `md`, and inputs are 16px on small screens (iOS zooms the page on focus otherwise).
- **`/ask` failures**: the backend returns 429 (quota) or 500 (outage, empty answer, missing key) with a readable string detail, which the frontend shows as is; `askQuestion` still rewrites a bare `500 Internal Server Error` (older backends) into a readable message. The free Gemini tier is ~20 requests/day (`429 RESOURCE_EXHAUSTED`): do not loop real `/ask` calls in tests, mock them with `src/api/__fixtures__/ask.json`.

## Hackathon Roadmap

The hackathon work (code exploration panel, zip ingestion, clusters, import cycles, churn/health scoring, blast radius and onboarding) is planned in docs/hackathon-roadmap.md as milestones H0-H8; milestone details and evidence live in docs/backend-improvements.md. Source code written for it carries no inline comments, explanatory comments or docstrings.

## Backend Development Workflow

- Before making backend changes, read docs/backend-improvements.md and inspect the relevant source code.
- Implement only the current issue or approved milestone.
- Explain the intended changes and affected files before implementation.
- Do not install new libraries, frameworks, or development dependencies without my explicit permission.
- Preserve existing API contracts unless a contract change is explicitly approved.
- Add or update regression tests for each confirmed defect.
- Do not modify .env, Git metadata, or existing repository data unnecessarily.
- Do not re-index repositories or invalidate stored graph data without explaining the consequences first.
- Run the relevant checks and report actual results.
- Update the backend improvement document with verified progress after each milestone.
- Stop at the end of each approved milestone and wait for my approval before continuing.

## Backend Testing and Validation

- Run backend tests using the project's approved test framework.
- Run `python -m compileall app` after relevant backend changes.
- Run frontend tests with `cd frontend && npm test` when an API
  response shape or HTTP status code changes.
- Run live integration tests only when requested and when the
  necessary servers are available.
- Report actual command results. Never claim a check passed
  unless it was executed successfully.

## Backend Testing Rules

- Tests must not perform real Git clones, make real Gemini calls,
  or trigger model downloads.
- Use temporary directories for repository, graph, and ChromaDB
  test data.
- Never modify the real data/ directory during automated tests.
- Mock external services and use controlled test fixtures.
- Add regression tests for confirmed defects.
- Preserve frontend compatibility unless an API contract change
  has been explicitly approved.

  ## Backend Milestone Workflow

- Read docs/backend-improvements.md before starting a task.
- Implement only the currently approved milestone.
- Explain affected files, acceptance criteria, tests, and API
  or data impact before making changes.
- Do not install dependencies, stage files, commit changes,
  or modify Git metadata without my explicit permission.
- Update docs/backend-improvements.md after verified completion.
- Update CLAUDE.md if the documented architecture or behavior changes.
- Preserve frontend workarounds until their removal has been
  verified as safe.
- Stop after each milestone and wait for approval.
