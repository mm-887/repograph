# Hackathon roadmap: Interactive Codebase Architecture & AST Explorer

Read this together with docs/backend-improvements.md (milestone template and evidence) and docs/frontend_roadmap.md. Milestones H0-H8 are implemented one at a time; each stops for approval.

## Problem statement (summary)

Build a repository intelligence engine that ingests GitHub repositories (URL or zip), parses source into an interactive dependency graph, computes architectural health metrics and recommends contributor onboarding pathways.

Pass tier: repository ingestion (URL or zip), interactive dependency atlas (imports, file linkages, clusters), code exploration panel (file contents, token counts, cyclomatic complexity, imports), search and filter with graph centering and dependency highlighting.

Victory tier: deep AST parsing (call graphs, circular import cycles), architectural health scoring (churn vs complexity heatmap, god files, hotspots), smart onboarding pathfinder (good-first-issue pathway with change blast radius).

## Audit method (2026-10-23)

Read CLAUDE.md and both docs, then app/main.py, parser/{pipeline,extractor}.py, graph/{store,vector_store,manifest}.py, github/sync.py, mcp_server.py and the frontend api, graph and graph-component sources. A grep of the whole source tree (excluding venv, node_modules and data) for complexity, cyclomatic, churn, cycle, simple_cycles, strongly_connected, token_count, tiktoken, zipfile, onboard, blast, good-first and hotspot found no matches. Classifications below are based on code paths and existing tests, not on the presence of related libraries.

Legend: I = Implemented, P = Partial, M = Missing, U = Unverified. BE = backend, FE = frontend.

## Requirement classification

### Pass tier

| # | Requirement | Status | Evidence / gap |
|---|---|---|---|
| F1a | Ingest public GitHub URL | I (BE+FE) | POST /repos/clone: app/github/repo_ref.py parse_repo_url, app/github/sync.py clone_repo (shallow, temp dir then rename, typed errors), repo lock, workload caps. FE cloneRepo and openRepo with drop recovery (frontend/src/api/workflow.ts). Tests: test_sync, test_repo_ref, test_api, test_concurrency, test_limits, workflow.test.ts. |
| F1b | Ingest zip archive | M (skipped by decision 2026-10-28; the PS marks zip optional with "/") | No upload route and no zipfile use. python-multipart is not installed, so UploadFile/Form needs a new dependency. |
| F1c | Parse directory tree and source files into an indexed structure | P | pipeline.iter_python_files walks with pruning but parses only *.py. Folders are not nodes and no file-tree endpoint exists. |
| F2a | Force-directed graph of module imports | I (FE) | ForceAtlas2 in a worker (frontend/src/graph/layout.ts), sigma WebGL. Import edges are typed imports (graph/resolver.py). Tests: model.test.ts, test_resolver.py. |
| F2b | File linkages (file-level view) | I (FE, H4) | Modules view: one node per file, edges weighted by aggregated cross-file links (frontend/src/graph/filesView.ts). filesView.test.ts. |
| F2c | Architectural clusters | I (FE, H4) | Folder-based packages with deterministic colours, a package legend and highlight (frontend/src/graph/clusters.ts). No community detection (declined). clusters.test.ts. |
| F2d | Hierarchical layout or 3D | M (optional) | Only 2D force-directed. The brief says force-directed or hierarchical, so 2D force-directed satisfies it. |
| F3a | Side-by-side code viewer with file contents | M | No endpoint returns source text. /graph omits code and /search metadata drops it (vector_store.py). Entity code is stored in the pickle (extractor.py), so a backend read path is cheap. The Inspector shows label, kind, file:line, degrees and neighbours only. |
| F3b | Token counts | M | Nothing is counted and no tokenizer is installed. A tree-sitter leaf-token count needs no dependency. |
| F3c | Cyclomatic complexity | M | Not computed. radon and lizard are not installed. It can be computed from the existing tree-sitter AST. |
| F3d | Import dependencies in the panel | P (FE) | The Inspector lists Imports and Imported by for the selected node (describeNeighbors in frontend/src/graph/model.ts), without imported names (edge names exist in the BE graph but /graph does not send them). |
| F4a | Find symbols and functions | I (FE+BE) | createSearch name ranking plus semantic /search merge (GraphOverlays.tsx); BE find_symbols for /query. Tests: model.test.ts, test_attribution_api.py. |
| F4b | Find files | P | Module nodes are searchable by basename, not by path or directory. |
| F4c | Instant graph centering | I (FE) | useGraphUi.focus animates the sigma camera (SigmaGraph.tsx). useGraphUi.test.ts. |
| F4d | Visual dependency highlighting | I (FE) | Selection neighbourhood and highlight(ids) for answers and call-chain traces (sigmaState.ts, Inspector TraceControls). trace.test.ts, useGraphUi.test.ts. |
| F4e | Filter | I (FE) | Node-kind and edge-kind toggles, package toggles and a path filter (H4). No filter by metric. |

### Victory tier

| # | Requirement | Status | Evidence / gap |
|---|---|---|---|
| V1a | Tree-sitter AST parsing | I (BE, Python only) | app/parser/python_parser.py, extractor.py. No JS/TS support. |
| V1b | Call graph and function dependencies | I (BE+FE), recall-limited | graph/resolver.link: scopes, MRO, super(), imports; strict, no type inference. FE trace, /query, MCP. test_resolver.py, test_extractor.py, liveGraph.test.ts (live, not run). |
| V1c | Circular import detection | M | No simple_cycles or SCC code anywhere. Import edges exist and networkx is installed. Edge type is the highest-priority kind, so cycle detection must test that imports is in kinds, and an import of an entity must be mapped to that entity's module. |
| V2a | Code churn | M | Clones are shallow (depth=1) so no history exists locally. The only git read is manifest.get_commit_sha (HEAD). GitPython is installed. |
| V2b | Complexity x churn heatmap, god files, hotspots | M | Depends on F3c and V2a. No metric colouring in the FE. |
| V2c | Health score | M | No scoring. |
| V3a | Good-first-issue pathway | M | No GitHub issues API usage. GITHUB_TOKEN is optional and unused. |
| V3b | Change blast radius | P | Building blocks exist: reverse BFS (bfs direction in), FE Callers trace (4 levels, 60 nodes), /ask impact questions. No file-level transitive blast radius, count or score. |
| V3c | Onboarding path recommendation | M | Nothing ranks entry points or low-risk starting files. |

### Supporting areas

| Area | Status | Notes |
|---|---|---|
| Graph persistence | I | Atomic pickle, mtime reload, manifest and index_status (test_registry, test_manifest, test_registry_refresh). |
| Source locations | I / P | Node ids hold 0-based rows; FE converts to 1-based. /ask lines are 1-based, /search is 0-based. /graph has no end line. |
| Semantic search and /ask | I | Chroma MiniLM, seed blending, BFS, budgeted prompt (test_rag_engine, test_llm). Real Chroma and Gemini behaviour is faked in tests. |
| MCP server | I | 5 tools covered by test_attribution_api. |
| Repository history access | M | HEAD SHA only. |
| Dependency constraints | n/a | BE has no python-multipart, radon or tiktoken. FE has no syntax highlighter, three.js or graphology metrics. |
| Testing constraints | n/a | unittest with tests/harness.py (fake vector store, no real git or Gemini). FE vitest offline fixtures. Gemini free tier is about 20 requests per day. |

## Design principles

- No new dependencies by default. Complexity and tokens come from the tree-sitter AST, cycles from networkx, churn from GitPython, zip handling from stdlib zipfile. python-multipart (H3) and a frontend syntax highlighter (H2) are allowed options that must be confirmed again before installing. Louvain community detection was declined.
- Metrics are computed at index time and stored on entities, with file-level rollups. This bumps GRAPH_SCHEMA_VERSION to 3, so existing pickles report schema_mismatch until re-indexed. Each re-index needs your approval first.
- API changes are additive: new endpoints and new optional fields, with zod fields marked optional so old backends and fixtures still parse.
- Every milestone follows the template in docs/backend-improvements.md and stops for approval. Nothing is staged or committed without permission.

## Decisions (2026-10-23 to 2026-10-26)

1. The /index (refresh=True) and /graph (layout=False) default flips are kept as approved contract changes (done in H0).
2. History for churn is an opt-in deepen (for example a history parameter on /index). The default index stays shallow.
3. Good-first-issue ranking is offline first. The GitHub issues API is a possible later milestone.
4. Optional dependencies allowed: python-multipart (no longer needed, zip ingestion skipped) and a frontend syntax highlighter (H2), each confirmed before install. No Louvain; clusters are directory-based.
5. Source code written for this work carries no inline comments, explanatory comments or docstrings.
6. Zip ingestion (F1b) is skipped (2026-10-28). H3 keeps only the directory tree. The optional edge `kinds` field on /graph is not added; the files view aggregates all edge types.

## Roadmap

### H0: Baseline repair (Verified)
See docs/backend-improvements.md.

### H1: Code exploration, backend (Verified)
See docs/backend-improvements.md.
- app/parser/metrics.py: cyclomatic complexity (1 plus decision points: if/elif, for, while, except, boolean operators, conditional expressions, comprehension filters, match cases; nested definitions excluded from their parent), tree-sitter leaf token count excluding comments, non-blank LOC.
- extractor.traverse attaches metrics to every entity; the module entity gets file totals, max complexity and import count.
- GET /repos/{o}/{r}/source?path= returns the file text with line count and a truncated flag, read from the checkout through checkout_path and the realpath containment check, with a size cap.
- GET /repos/{o}/{r}/node?id= returns name, type, repo-relative file, 1-based start and end lines, metrics, imports with names, importers, callers and callees.
- /graph nodes gain optional data.file, data.end_line and data.metrics.
- GRAPH_SCHEMA_VERSION becomes 3.
- Constraint: vector_store.index_entities copies every entity key except code into Chroma metadata and Chroma accepts only scalar values, so metrics must be excluded or flattened.

### H2: Code exploration, frontend (Verified)
See docs/backend-improvements.md.
- Inspector Code tab fetching /source, scrolling to and highlighting the node's lines, showing tokens, complexity, LOC and imports with names; side-by-side on lg, sheet on mobile.
- Optional lazily loaded syntax highlighter (confirm package before installing; add to optimizeDeps.include). Plain pre is the fallback.
- Search by file path. zod fields optional; new fixture captured from the real backend.

### H3: Directory tree (zip ingestion skipped) (Verified, automated checks only)
See docs/backend-improvements.md.
- Zip upload (POST /repos/upload, safe extraction, python-multipart) is dropped by decision; the manifest source field and the no-origin refresh skip are not needed.
- GET /repos/{o}/{r}/tree returns the directory tree of indexed files with per-file metrics and per-folder rollups, built from the stored graph (no re-index beyond the schema 3 one already pending).
- FE collapsible file tree: clicking a file focuses its module node and opens the Code tab; clicking a folder highlights its files on the graph; complexity badge per file. Details and acceptance criteria in docs/backend-improvements.md.

### H4: Atlas clusters and files view (Verified)
See docs/backend-improvements.md.
- Frontend only, no backend change and no schema bump. Everything derives from the built graph (NodeAttrs.file).
- Colour by package: nodes take a colour from their folder (depth-limited, long tail grouped as "other", root files as "(root)", externals as "external"), with a legend that highlights a folder's files.
- Files view: one node per module, weighted edges aggregating every cross-file edge type (calls, inherits, defines, imports); the optional edge `kinds` field is not added.
- Selecting a module in either view opens the existing Inspector Code tab. Details and acceptance criteria in docs/backend-improvements.md.

### H5: Circular import detection (Deferred: future work, decided 2026-10-28)
- app/graph/analysis.py builds a module-level import digraph (entity targets mapped to their module, kinds containing imports). Strongly connected components with more than one module are the cycles, each with one representative path.
- GET /repos/{o}/{r}/cycles and an MCP tool; FE Cycles panel that highlights a cycle. Tests: 2-cycle, 3-cycle, __init__ re-export, acyclic.

### H6: Churn and health scoring (Deferred: future work)
- Opt-in history deepen under the repo lock. app/github/history.py reads git log --numstat into per-file commits, lines added and deleted, authors and last change. Never deletes data.
- analysis.health: complexity x churn hotspot, fan-in and fan-out, LOC, god-file detection by percentile, documented weighted repo score.
- GET /repos/{o}/{r}/health; FE colour-by-risk mode using attribute bindings (no sigma reducers) and a hotspot table. Tests use fake git log fixtures.

### H7: Blast radius and onboarding pathfinder (Deferred: future work)
- analysis.blast_radius: transitive reverse closure over calls, inherits and module imports grouped by file, with counts and a score. GET /repos/{o}/{r}/impact?target= (find_symbols, 409 on ambiguity like /query).
- Onboarding ranking of good first files (low complexity, low blast radius, moderate churn, not tests) with a reading order (entry points, core hubs, leaves). GET /repos/{o}/{r}/onboarding. Offline first; GitHub issues are a later option.
- FE Onboarding panel and a Blast radius button next to Trace.

### H8: Polish
- End-to-end manual pass (clone or zip, atlas, code panel, cycles, heatmap, onboarding, ask), CLAUDE.md updates, live tests only on request.

## Critical files

- Backend: app/parser/extractor.py, new app/parser/metrics.py, new app/graph/analysis.py, new app/github/history.py, app/graph/store.py (schema 3), app/graph/vector_store.py, app/main.py, app/mcp_server.py, app/config.py, tests/harness.py and new test modules per milestone.
- Frontend: src/api/{schemas,endpoints,hooks}.ts and __fixtures__, src/graph/{model,palette}.ts, components/graph/{Inspector,GraphOverlays,SigmaGraph}.tsx, new code, cycles, health and onboarding panels.
- Reuse: repo_ref.checkout_path and validate_repo_id, pipeline._inside and iter_python_files, store.display_path, find_symbols, ambiguity_detail and bfs, repo_lock.repo_operation, sync._rmtree and the temp-then-rename pattern, FE traceFrom, useGraphUi.highlight and focus, createSymbolIndex, toRepoRelativePath.

## Verification per milestone

- venv/Scripts/python -m unittest discover -s tests, plus python -m compileall app. Tests use fixture repos in temp directories with no real git, Gemini or model download.
- cd frontend && npm test && npm run lint && npm run build whenever a response shape changes.
- Manual run (uvicorn and npm run dev) against an indexed small repo, only after re-indexing for the new schema is approved.
- Record actual results in docs/backend-improvements.md and stop for approval.
