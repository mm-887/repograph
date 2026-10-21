Current Milestone: M5 verified, awaiting approval to start M6 (update this line when a milestone is approved or verified)

Global Constraints

Do not install new libraries, frameworks, or development dependencies without my explicit approval.

Do not modify .env, Git metadata, or unrelated project files.

Do not perform real Git clones, call Gemini, or download embedding models during automated tests.

Tests must use temporary directories and mocked external services wherever possible.

Never modify the real data/ directory during automated tests.

Preserve existing API response structures and status-code behavior unless a change is explicitly approved.

Do not automatically delete existing repositories, graph pickles, or ChromaDB collections.

Do not re-index repositories or invalidate persisted data without explaining the consequences and obtaining approval.

Implement one approved milestone at a time.

Do not stage or commit files unless explicitly instructed.

Report actual validation results; never claim that an unexecuted test has passed.

Frontend Error-Mapping Reference

Check this before choosing any status code. frontend/src/api/client.ts httpError maps responses as follows: 404 → not_found, 422 → validation, 502/503/504 → unreachable, any other status ≥ 500 → server, any other 4xx → client. A string detail is shown to the user. An "unreachable" error makes openRepo (frontend/src/api/workflow.ts) treat the request as a dropped connection and poll /debug for up to 10 minutes. Ordinary failures must therefore never use 502–504.

Issue Status Definitions

Planned: Not started.

In progress: Implementation is underway.

Verified: Acceptance criteria have passed and validation evidence is recorded.

Blocked: Work cannot proceed without a decision or external dependency.

Standard Issue Template

Every issue must document:

Problem: The confirmed defect or risk.

Implementation: The proposed solution.

Status: Planned / In progress / Verified / Blocked.

Affected files: Actual files verified before implementation.

Acceptance criteria: Observable, testable outcomes.

Tests: Required regression tests.

API contract impact: None, or the exact approved change.

Data impact: Whether stored repositories, graph pickles, ChromaDB collections, or caches are affected.

Completion evidence: Actual commands, results, unresolved issues, and commit SHA if applicable.

Milestone M0 — Backend Test Harness

Status: Verified

Problem

The backend has no dedicated automated test suite. Existing defects in indexing, graph construction, persistence, and question answering are therefore difficult to detect automatically.

The application also has import-time configuration requirements and initializes the embedding model and ChromaDB in the vector-store module. Tests must avoid triggering external services or modifying real project data.

Implementation

Establish a backend test directory, preferably tests/.

Use Python's built-in unittest initially to avoid installing an additional dependency.

Reuse the installed FastAPI testing dependencies where feasible.

Introduce shared test helpers that redirect repository, graph, and ChromaDB storage to temporary directories.

Mock Git operations, vector-store calls, and the LLM provider.

Keep production behavior unchanged unless a minimal testability change is essential and separately approved.

Import-time side effects that the harness must neutralize before importing app.main, app.parser.pipeline, or app.rag.engine:

- app/config.py raises ValueError without GITHUB_TOKEN, so set a dummy value in the test environment. It also creates data/graphs on import.
- app/graph/vector_store.py creates data/chromadb and opens a PersistentClient on the real directory. It also loads, and may download, the all-MiniLM-L6-v2 model. Install a fake app.graph.vector_store module in sys.modules first, providing search, index_entities and embedding_func, so the real module never runs.
- config.REPOS_DIR, GRAPHS_DIR and CHROMA_DIR are read when called. Patch them to temporary directories for each test.
- registry.REGISTRY is a module-level cache. Clear it between tests.

Test command: venv/Scripts/python -m unittest discover -s tests -v, run from the repository root.

Acceptance Criteria

Tests can import and exercise relevant backend functions without requiring a real Gemini API call, Git clone, or embedding-model download.

Tests never modify the real data/ directory.

Representative graph, indexing, and API behavior can be tested deterministically.

The test suite runs with the approved environment and no unapproved dependencies.

Existing frontend tests, type-checking, and build behavior remain unchanged.

Tests

Verify that test configuration uses temporary storage directories.

Verify that external services are mocked.

Verify that running the suite leaves production data untouched.

API Contract Impact

None.

Data Impact

None; all test data must be isolated and temporary.

Completion Evidence

Record the test command, number of tests run, failures, and any remaining limitations.

Verified (no production code changed; no commit made):

- Command: `venv/Scripts/python -m unittest discover -s tests -v`, run from the repository root.
- Result: Ran 39 tests, OK, 0 failures, 0 errors. A second run gave the same result (39 OK), so runs are independent.
- Files added: tests/harness.py, tests/test_harness.py, tests/test_graph_store.py, tests/test_pipeline.py, tests/test_api.py.
- Harness: sets a dummy GITHUB_TOKEN and imports app.config with load_dotenv patched (the real .env is never read); installs a fake app.graph.vector_store in sys.modules (chromadb and sentence_transformers are asserted not to load); patches REPOS_DIR, GRAPHS_DIR and CHROMA_DIR to a per-test temp directory; clears REGISTRY; guards git.Repo.clone_from and google.genai.Client so any call fails the test; uses a FakeLLM.
- Production data: test_full_flow_leaves_real_data_untouched snapshots data/graphs, data/repositories and data/chromadb before and after an index, graph and ask flow and asserts they are identical. The data/ directory mtimes were also unchanged after the suite.
- Frontend (unchanged): `npm test` 115 passed / 28 skipped (live tests), `npm run lint` clean, `npm run build` succeeded.
- No new dependencies: fastapi.testclient uses httpx, already installed (0.28.1).

Remaining limitations:

- Importing app.config still runs os.makedirs on the real data/graphs. It is a no-op while the directory exists, but would create an empty directory on a fresh checkout. Removing it needs a production change.
- app/mcp_server.py is not covered.
- The real vector_store.py logic (chunking, stale-ID deletion) is faked, so it is untested. M4 needs a fake Chroma client.
- The data snapshot check can false-fail if a live backend writes to data/ during the run; stop uvicorn first.
- The tests pin current behavior, including known defects (for example the "Repo already exists" string match and the 500 on other clone errors). Later milestones will update those tests deliberately.

Milestone M1 — Repository Validation and Safe Cloning

Status: Verified (see Completion Evidence at the end of this milestone)

Scope: Issue 3 followed by Issue 1.

Issue 3 — Repository Paths Are Not Sufficiently Validated

Problem

Repository owner and name values are not consistently validated before being used to construct filesystem paths. Malformed URLs, path traversal sequences, unsupported URL schemes, and unexpected hosts may reach the cloning or indexing logic.

Implementation

Create one shared repository-identifier and URL-validation function used by cloning and indexing.

Accept the intended GitHub URL format:

https://github.com/<owner>/<repo>

Allow an optional .git suffix and optional trailing slash.

Explicitly decide whether to accept the owner/repo shorthand. The frontend already validates and canonicalizes URLs before sending them (frontend/src/api/endpoints.ts), so accepting the shorthand matters only for direct API and MCP callers.

Do not change the letter case of owner or repository names. Existing data uses mixed-case keys (for example data/graphs/mm-887_RapidSOS.pickle), and lowercasing would orphan existing checkouts, pickles and ChromaDB collections.

Return string details for rejections, for example HTTPException(400, "..."). FastAPI's automatic 422 validation errors have a list-shaped detail.

Validate owner and repository characters according to documented rules. Reject traversal components such as . and ...

Reject unsupported schemes, non-GitHub hosts, malformed URLs, and GitHub web-page URLs such as /tree/main.

Validate /index owner and repository path parameters using the same rules.

Resolve and verify filesystem paths before reading, cloning, or indexing. Ensure the resolved path remains inside the intended repository storage directory.

Handle repository names rejected by ChromaDB's collection naming rules explicitly. Prefer clear validation errors unless a different collection-naming scheme is separately approved.

Acceptance Criteria

Valid supported GitHub URLs are accepted and normalized consistently.

Malformed URLs, unsupported hosts, traversal paths, and invalid identifiers are rejected before filesystem traversal or cloning.

/index cannot access directories outside repository storage.

The same repository URL resolves to the same canonical owner/repository identifier.

Validation failures return an appropriate client-error response and do not expose secrets or internal stack traces.

Tests

Test valid URLs, .git suffixes, trailing slashes, and the approved shorthand.

Test malformed URLs, file://, non-GitHub hosts, /tree/main, .., and encoded backslashes.

Test path containment, including confirmation that invalid requests never invoke recursive file discovery.

Test that unsupported repository names fail before indexing begins.

API Contract Impact

Existing valid requests should continue to work. Invalid requests should fail earlier with a documented 400 or 422 response. Exact rejection codes must be kept consistent across endpoints.

Data Impact

No automatic deletion or migration of existing repository data.

Issue 1 — A Failed Clone Leaves a Poisoned Folder

Problem

The cloning implementation creates the final repository directory before cloning succeeds. A failed or interrupted clone may leave an empty or partial directory. A subsequent request may incorrectly treat that directory as an existing checkout and index incomplete data.

Implementation

Clone into a uniquely named temporary directory under an appropriate location within data/. Use a dedicated folder such as data/tmp, not a folder inside data/repositories/{owner}/, so that existence checks and indexing never see half-cloned folders. It must be on the same volume as data/repositories so the final rename is atomic.

Windows notes: git writes read-only files under .git/objects, so a plain shutil.rmtree of a failed clone raises PermissionError. Cleanup needs an error handler that clears the read-only bit and retries. os.replace/os.rename of a directory fails if the target already exists.

Publish the checkout at its official path only after cloning succeeds.

Clean up the temporary directory on failure.

Handle the final move or publication failure safely without leaving a misleading official checkout.

Replace exception-message substring matching, such as "Repo already exists", with explicit error types or otherwise unambiguous error handling.

Use the shared repository-URL parser for both the clone and existing-checkout reuse paths.

Detect pre-existing suspicious folders and report them without deleting them automatically.

Acceptance Criteria

A failed or interrupted clone does not leave a partial official checkout.

A successful clone produces a valid checkout at the intended path.

Repeated clone requests follow the documented existing-checkout behavior. Today a valid existing checkout is reused and re-indexed with a 200 response. Preserve this unless a change is approved.

URLs ending in .git are handled consistently by the clone and reuse paths.

Error responses do not trigger the frontend's backend-unreachable retry behavior for ordinary clone failures.

Tests

Mock a successful clone and verify publication to the final location.

Mock clone failures and verify temporary-directory cleanup.

Simulate a publication failure.

Test repeated requests and .git URL normalization.

Verify that pre-existing suspicious folders are reported without automatic deletion.

API Contract Impact

Preserve existing successful responses. Use documented client-error responses for invalid or missing repositories and avoid 502–504 for ordinary clone failures, because the frontend interprets those codes as backend connectivity failures.

Data Impact

Existing checkouts and stored graphs must not be deleted automatically. Temporary failed clones must be cleaned up safely.

M1 Completion Evidence (no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests -v` ran 61 tests: OK, 1 skipped (the symlink-escape test, because symlinks are unavailable for this Windows user). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 115 passed, 28 skipped, unchanged. `data/` still holds only chromadb, graphs and repositories (no `data/tmp` created by the tests).
- New: app/github/repo_ref.py (InvalidRepoError, RepoRef, validate_repo_id, parse_repo_url, checkout_path). Changed: app/github/sync.py, app/main.py, app/parser/pipeline.py, app/config.py (TMP_DIR). Tests added: tests/test_repo_ref.py, tests/test_sync.py; updated: tests/harness.py, test_api.py, test_pipeline.py.
- Accepted input: https://github.com/<owner>/<repo> with optional .git and/or trailing slash, plus the owner/repo shorthand (approved). Owner: GitHub rule, no underscore. Repo: [A-Za-z0-9._-]{1,100}, not . or .., no Windows reserved device names. The Chroma collection name `owner.repo` must not contain `..`, must end alphanumeric and must not look like an IPv4 address. Case is preserved.
- Responses: invalid input on /repos/clone and /repos/{owner}/{repo}/index is 400 with a string detail; an existing folder that is not a git checkout (no .git/HEAD) is 409 and is never deleted; a failed clone is 500 with a sanitized message; no 502-504 anywhere. Valid requests and the /index 404 are unchanged. A valid existing checkout is still reused and re-indexed with 200, now also for `.git` and shorthand URLs. `full_path` is now the resolved (realpath) checkout path.
- Clone now goes to data/tmp/<owner>_<repo>-XXXX, and is renamed to data/repositories/<owner>/<repo> only after success. Failure and publish-failure cleanup is covered by tests, including read-only files.
- Data impact: none. No data deleted, migrated or re-indexed.

Remaining limitations / follow-ups:

- Read routes (/graph, /query, /search, /ask, /debug) and registry._get_graph_path still take unvalidated names (kept out of M1 by decision). On Windows an encoded backslash in a path parameter could point the pickle path outside data/graphs, and pickle.load of such a file is unsafe. Propose handling this in M2 or Issue 13.
- An interrupted process can leave stale directories in data/tmp. They are not swept automatically.
- Two simultaneous clones of the same repository in one process are not serialized (M2). The loser's rename fails and it returns the 500 "Clone failed".
- The frontend's client-side URL normalization in normalize.ts is kept as is.
- The symlink-escape test was skipped in this environment, so that containment path was not exercised.

Milestone M2 — Concurrent Operation Safety

Status: Verified (see M2 Completion Evidence at the end of this milestone)

Approved scope additions: the atomic pickle write (first bullet of Issue 5, M4) and validation of the read routes (M1 follow-up) were pulled into M2.

Issue 2 — Concurrent Clone and Index Operations Can Interfere

Problem

Multiple requests for the same repository can attempt cloning or indexing concurrently. This can cause incomplete reads, interleaved ChromaDB writes, or inconsistent graph persistence.

Implementation

Add a per-repository lock around the complete clone-to-index sequence.

Apply the same lock to /index operations.

Reject conflicting operations with HTTP 409 Conflict.

Define which read operations can continue while indexing is in progress.

Initially, allow /graph and /ask to read the last successfully persisted graph where safe; do not expose partially written state.

Document that an in-memory lock coordinates only requests within the same process. It does not automatically coordinate multiple backend worker processes or the separate MCP server.

Acceptance Criteria

Only one clone or index operation per repository can execute at a time within the defined locking scope.

Concurrent conflicting requests receive a consistent 409 response.

Different repositories can still be processed independently.

An operation that fails releases its lock.

No request reads an incomplete checkout as if it were a successfully indexed repository.

Tests

Simulate two concurrent clone requests for the same repository.

Simulate two concurrent index requests.

Verify that only one operation enters the protected section.

Verify that the lock is released after success and failure.

Verify the documented HTTP 409 response.

API Contract Impact

HTTP 409 becomes a documented response for conflicting operations. The frontend already categorizes ordinary 4xx responses as client errors, but the resulting message must remain clear.

Data Impact

No intentional data migration. Locking must protect existing repository and index data from concurrent modification.

M2 Completion Evidence (no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 79 tests: OK, 1 skipped (the symlink-escape test, as in M1). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 115 passed, 28 skipped, unchanged. `data/` still holds only chromadb, graphs and repositories; no `data/tmp` was created and the 6 pickles are untouched.
- New: app/github/repo_lock.py (`repo_operation`, `RepoBusy`). Changed: app/main.py, app/graph/registry.py. Tests added: tests/test_repo_lock.py, tests/test_concurrency.py, tests/test_registry.py.
- Lock: one in-memory, non-blocking lock per repository, keyed case-insensitively (Windows paths and GitHub names are case-insensitive; stored names keep their case). `/repos/clone` holds it across clone, index and store; `/repos/{owner}/{repo}/index` holds it across the existence check, index and store. It is released on success, failure and `BaseException`. Different repositories run independently.
- Responses: a conflicting `/clone` or `/index` returns 409 with the string detail "{owner}/{repo} is already being cloned or indexed; wait for it to finish and try again." (the frontend shows it as a `client` error; no 502-504). Invalid `/clone` input still returns 400 before locking. While a clone of the same repo runs, `/index` now returns 409 instead of 404. The existing 409 for a non-git folder is unchanged. All successful responses are unchanged.
- Reads: `/graph`, `/query`, `/search`, `/ask` and `/debug` take no lock and keep serving the last persisted graph (the cached object, or a pickle that is now replaced atomically). They now validate owner/repo and return 400 with a string detail for invalid names (previously 404, 200 `{error}` or 500). `/debug` on a valid but unindexed repo still returns 200 `{error}`.
- Pickles: `store_graph` writes to a temp file in data/graphs and `os.replace`s it; a failed write keeps the old pickle and cached graph and removes the temp file. `registry._get_graph_path` validates names, which also covers the MCP server's `get_graph` and `rag/engine.py`.
- Data impact: none. No data deleted, migrated or re-indexed; existing pickle names are unchanged.

Remaining limitations / follow-ups:

- The lock coordinates only threads in one process. Multiple uvicorn workers and the separate MCP server process (whose `repo_clone` tool calls `clone_repo` directly, unlocked) are not covered.
- Chroma reads (`/search`, the vector step of `/ask`) during an index can see a mix of old and new vectors; graph/vector consistency belongs to M4 (Issue 5/6).
- The frontend does not treat a 409 from `/clone` as "in progress" (not polling `/debug`); it shows the detail as a client error. This was left as a possible follow-up.
- The remaining Issue 5 work (manifest, ordering of Chroma deletes vs. the pickle write) is still in M4.

Milestone M3 — RAG Retrieval Quality

Status: Verified (see M3 Completion Evidence at the end of this milestone)

Scope: Issue 4.

Issue 4 — Question Answering Can Discard Useful Retrieval Results

Problem

The /ask implementation may discard initial semantic-search results after resolving a starting node and use only the graph-traversal neighborhood. An incorrect starting node can therefore lead to irrelevant context.

Additionally, the code context sent to Gemini does not have a firm overall size limit. Large modules or classes may increase latency and cost.

Seed scoring also has issues: a later chunk can overwrite a better score for the same entity, and generic symbol names can receive excessive lexical weight.

Implementation

Retain relevant semantic-search results alongside graph-traversal nodes.

Deduplicate entities and retain the best score or most relevant representation for each entity.

Apply a documented selection strategy for combining vector results and traversal results.

Introduce a configurable context budget.

Truncate oversized code bodies with an explicit truncation marker.

Prefer a compact signature or summary for oversized module-level seeds instead of always inserting an entire module.

Preserve consistent source attribution and line numbering. Keep the current 0-based line values in this milestone. The switch to 1-based lines belongs to Issue 10, together with the frontend change.

The frontend requires sources to line up index-for-index with traversed_path (createSymbolIndex in frontend/src/graph/model.ts). If merged vector hits are cited as sources, append them to both lists in the same order, or leave them out of both.

select_nodes_for_full_code calls embedding_func, so tests need the M0 fake vector store.

Do not make real Gemini calls in automated tests; use a fake LLMProvider and inspect the generated prompt.

Keep changes confined to retrieval and context selection unless another modification is explicitly approved.

Acceptance Criteria

Useful vector-search results are not discarded solely because a seed node was found.

Duplicate entities do not consume context repeatedly.

The best result for an entity is retained according to the documented scoring rule.

Generated context never exceeds the configured budget.

Truncation is explicit and does not corrupt source metadata.

Relevant graph traversal information remains available.

Existing /ask response structures remain compatible with the frontend unless an API change is explicitly approved.

When no reliable source is available, the answer does not fabricate one.

Tests

Use a fake search implementation and fake LLM provider.

Verify that relevant vector hits are merged with traversal nodes.

Verify deduplication and best-score selection.

Test oversized functions, classes, and modules.

Verify that the prompt stays within the configured character or token budget.

Test empty search results, missing seeds, and failed traversal.

Verify that source references remain consistent with the frontend schema.

API Contract Impact

The default expectation is to preserve the current response schema. Any new source field, hydration marker, or altered relationship between sources and traversed_path requires explicit approval and corresponding frontend schema and test updates.

Data Impact

No stored graph or vector-index migration is expected from the initial retrieval-only change.

Configuration Decision

A 24,000-character context budget is a proposed starting value, not an established requirement. Confirm the budget and the number of additional vector hits before implementation.

Decided (2026-10-21): 24,000-character budget, up to 3 extra vector hits, search stays at n_results=5, and merged hits are prompt-only (not added to sources or traversed_path).

M3 Completion Evidence (no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 96 tests: OK, 1 skipped (the symlink-escape test, as before). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 115 passed, 28 skipped, unchanged. `data/` still holds only chromadb, graphs and repositories. No live `/ask` call was made.
- Changed: app/rag/engine.py, app/config.py (RAG_CONTEXT_CHAR_BUDGET=24000, RAG_SNIPPET_CHAR_LIMIT=8000, RAG_MAX_EXTRA_VECTOR_HITS=3, all env-overridable). Added: tests/test_rag_engine.py (17 tests). Existing test_api.py ask tests pass unchanged.
- Selection strategy: relationships first, then the seed's code, then the other `select_nodes_for_full_code` picks, then one-line metadata for the remaining BFS nodes, then up to 3 deduplicated vector hits not already in the traversal, in a separate `<semantically_related>` prompt section. Relationships, code and related hits share one character budget (an "omitted" marker space is always reserved), so they never exceed it. The fixed wrapper tags and the system prompt are outside the budget.
- Truncation: a code body over the per-snippet limit (or the remaining space) is cut and ends with `... [truncated: showing N of M chars]`. Line numbers are copied from the node and stay 0-based. A module over the limit is replaced by an outline (name, lines and first line of each definition in that file) and reported as `metadata`.
- Seed scoring: a later chunk can no longer lower an entity's semantic score (the best rank is kept). Lexical matches ignore tokens under 3 characters and common question words, give 0.8 to leaf-only matches, and are scaled by name ambiguity (1 candidate 1.0, 2-3 candidates 0.5, more 0.25). `/debug` uses the same function, so its seed matches `/ask`.
- Robustness: `bfs` returning None, missing vector metadata, no graph, and duplicate chunks in the fallback path no longer crash or repeat.
- API contract: unchanged. `sources` still lines up index-for-index with `traversed_path` (BFS nodes only). `hydrated` is `full_code` only when code was actually put in the prompt. `"No context found"` is still a plain string.
- Data impact: none; no re-index or migration needed.

Remaining limitations / follow-ups:

- Merged vector hits are not cited in `sources` (that needs a contract change; candidate for Issue 10).
- A truncated body still reports `hydrated: "full_code"`, because the frontend enum has no third value.
- The budget counts characters, not tokens.
- The seed ranking change was only tested on small fixtures, not against a real indexed repo (that would need a live Gemini call and Chroma).
- The `/debug` reverse-keyword list still differs from `/ask`'s regex (Issue 10).

Milestone M4 — Persistence and Indexing Robustness

Status: Verified (see M4 Completion Evidence at the end of this milestone; covers Issues 5, 6 and 7)

M4 Completion Evidence (no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 134 tests: OK, 2 skipped (the two symlink-escape tests; symlinks are unavailable for this Windows user). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 115 passed, 28 skipped, unchanged. `data/` still holds only chromadb, graphs and repositories; the 6 pickles are untouched and no manifest or `data/tmp` was created. No live clone, `/ask` or re-index was run.
- New: app/graph/manifest.py, tests/test_vector_store.py (runs the real vector_store.py against a fake Chroma collection), tests/test_manifest.py, tests/test_registry_refresh.py, tests/test_pipeline_isolation.py, tests/test_api_manifest.py. Changed: app/parser/pipeline.py, app/parser/extractor.py, app/graph/vector_store.py, app/graph/registry.py, app/graph/store.py (GRAPH_SCHEMA_VERSION = 1), app/config.py (INDEX_MAX_FILE_BYTES), app/main.py, tests/harness.py, tests/test_pipeline.py, tests/test_api.py and tests/test_concurrency.py (patch `index_repo` instead of `process_repo`).
- Manifest: `data/graphs/{owner}_{repo}.manifest.json`, written atomically. `index_repo` writes it as `indexing` (index_id, started_at, commit_sha from the local checkout HEAD, file report) before any store changes, then as `complete` (graph counts, vector counts, completed_at) after the vector upsert and the pickle write both succeed. `index_status` returns `legacy` (no manifest), `incomplete`, `schema_mismatch`, `graph_mismatch` or `consistent`.
- Vector store: existing IDs are fetched with `include=[]`, duplicate IDs are dropped, stale IDs are computed before the first write and deleted (in batches) only after every upsert batch succeeded. `index_entities` now returns `{documents, stale_deleted}`. Recovery after a failed upsert: nothing is deleted, the manifest stays `indexing`, and running `/index` again repairs the collection.
- Cache refresh: `get_graph` compares the pickle's (mtime_ns, size) with the one it loaded and reloads when it changed, so the MCP server picks up a re-index done by uvicorn. A corrupt or non-RepoGraph replacement is logged and the previous cached graph keeps being served, without retrying until the file changes again. A missing pickle keeps the cache. Non-consistent index status is logged as a warning on every load.
- Indexing: files are found with a pruning `os.walk` (excluded at any depth: .git .hg .svn venv .venv site-packages node_modules __pycache__ .tox .nox .eggs .mypy_cache .pytest_cache and any folder holding pyvenv.cfg; `build` and `dist` at the repo root only). Files over INDEX_MAX_FILE_BYTES (1 MB default), symlinks leaving the checkout, and files whose parsing or extraction raises (including RecursionError) are skipped with a reason code (`too_large`, `outside_repo`, `parse_error:<Exc>`, `extract_error:<Exc>`), logged, and recorded (first 200) in the manifest. The extractor decodes with `errors='replace'` and ignores definitions with no name.
- API contract: `/debug` gains an `index` object (status, state, commit_sha, indexed_at, graph_schema_version, files_parsed, files_skipped) when the graph is loaded (approved). Nothing else changed; `/debug` on an unindexed repo is still `{error}`. The frontend zod schema strips the unknown key.
- Data impact: none applied. The 6 existing pickles have no manifest and report `legacy`. The next manual re-index of a repo can produce a different graph (excluded folders, oversized or previously crashing files) and will delete stale vectors for files that are no longer indexed.

Remaining limitations / follow-ups:

- `/debug` reports `incomplete` while an index is running, and the other read routes do not consult the manifest.
- Extraction is still recursive; deeply nested files are skipped, not parsed.
- The manifest is not locked across processes (same limitation as M2), and the stale `data/tmp` directories from an interrupted clone are still not swept.
- The vector store tests use a fake Chroma collection, so real Chroma behaviour (for example its duplicate-ID rejection) is assumed, not exercised.
- `commit_sha` is the local checkout's HEAD; the checkout is still not refreshed from upstream (Issue 14).

Issue 5 — Persistence Writes Are Not Atomic

Problem

ChromaDB updates may complete before graph persistence. A crash between the two operations can leave the graph and vector store inconsistent. Writing a pickle directly to its final file can also leave a corrupt file after an interrupted write.

Implementation

Write graph pickles to a temporary file and atomically replace the final file only after the write succeeds.

Calculate which vector IDs are stale before modifying the collection.

Delete stale IDs only after every required upsert batch succeeds.

Record an index manifest containing the repository commit SHA, index time, and graph schema version where available.

Define recovery behavior for partial ChromaDB failures.

Acceptance Criteria

A failed graph write leaves the previous persisted graph intact.

A failed vector upsert does not prematurely delete stale IDs.

The system can detect and report a graph/vector consistency problem.

Successful indexing records the intended version metadata.

Tests

Simulate failure during pickle writing and verify that the old graph remains readable.

Simulate failure during a vector upsert batch.

Verify that stale IDs are deleted only after successful upserts.

Verify manifest creation and version information.

API Contract Impact

No intentional API response change.

Data Impact

Existing pickle and ChromaDB data must remain readable. Recovery and migration procedures must be documented before modifying stored graph structures.

Issue 6 — Cached Graphs Become Stale Across Processes

Problem

The in-memory registry never reliably invalidates its cache when a graph is re-indexed by another process. The MCP server can therefore retain an old graph while reading a newer ChromaDB collection.

Implementation

Introduce a reliable mechanism to detect when persisted graph data changes.

As an initial approach, reload the graph when the pickle modification time or version manifest changes.

Ensure that cache replacement happens safely after successful persistence.

Acceptance Criteria

A process can detect that the persisted graph has changed.

The graph cache and vector index reflect a consistent indexed version.

A failed reload does not silently replace a valid cached graph with a broken one.

Tests

Load a graph, update its persisted representation, and verify that the cache refreshes.

Simulate an invalid or corrupt replacement and verify safe failure behavior.

API Contract Impact

No intentional API response change.

Data Impact

No schema migration unless the solution requires one.

Issue 7 — One Bad File Can Abort the Entire Index

Problem

Some parsing and extraction failures are not isolated per file. Invalid UTF-8 text, deeply nested generated code, or oversized files can fail the repository's indexing pipeline. Vendored and build directories may also be scanned unnecessarily.

Implementation

Catch per-file errors around both parsing and entity extraction.

Use appropriate tolerant decoding where parsing failures would otherwise abort the complete run.

Make recursive extraction iterative or handle recursion failures per file.

Exclude directories such as .git, venv, .venv, site-packages, node_modules, and build where applicable.

Add a documented file-size limit.

Record skipped files and errors without exposing secrets or aborting the entire index unnecessarily.

Acceptance Criteria

One malformed file does not prevent unrelated valid files from being indexed.

Excluded directories are not traversed.

Oversized files are handled predictably.

Skipped files are observable through logs or index metadata.

Tests

Test invalid encodings, extraction failures, deeply nested syntax, and oversized files.

Verify exclusion rules.

Verify that valid files are still indexed after another file fails.

API Contract Impact

Successful response behavior should remain compatible. Any new skipped-file reporting structure requires approval.

Data Impact

The resulting graph may change after indexing because excluded or previously unprocessed files are handled differently. Re-index affected repositories after validation.

Milestone M5 — Graph Correctness

Status: Verified (see M5 Completion Evidence at the end of this milestone; covers Issues 8 and 9, plus the calls-only part of Issue 11)

Approved decisions (2026-10-21): unknown receivers are dropped (strict resolution); `/graph` edges gain an additive `type` field and the frontend uses it; nested definitions use qualified names (`Class.method.inner`, `Outer.Inner.method`); `/query` callers and callees are calls-only (pulled forward from Issue 11; ambiguity handling stays in M6).

M5 Completion Evidence (no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 185 tests: OK, 2 skipped (the two symlink-escape tests, as in M4). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (was 115 / 28; the 8 new tests are in model.test.ts), `npm run lint` clean, `npm run build` succeeded. `data/` still holds only chromadb, graphs and repositories; the 6 pickles are untouched and no manifest or `data/tmp` was created. No live clone, `/ask`, re-index or live frontend test was run.
- New: app/graph/resolver.py, tests/test_extractor.py (11 tests), tests/test_resolver.py (36 tests). Changed: app/parser/extractor.py (rewritten), app/parser/pipeline.py (`link(...)` replaces the `add_relationship` loop), app/graph/store.py (calls-only `get_callers`/`get_callees`, `GRAPH_SCHEMA_VERSION = 2`, unused import removed), app/main.py (`type` on `/graph` edges), frontend/src/api/schemas.ts, frontend/src/graph/model.ts, frontend/src/graph/model.test.ts, frontend/src/graph/liveGraph.test.ts. Tests updated: tests/test_api.py (edge shape, typed edges, `/query` ignores inherits/defines), tests/test_graph_store.py.
- Extractor: definitions get qualified names and a `defines` edge from their direct parent scope (module, class or function); a function nested in a method is no longer attached to the class. Calls are attributed to the innermost scope, so module-level calls (`main()` under `if __name__ == "__main__"`) belong to the module entity and class-body calls to the class. `super()` is kept as a marker and any other non-name receiver (`make().run`, `items[0].run`) becomes `<expr>`, which the resolver drops. Bases are reduced to dotted names (`Generic[T]` -> `Generic`; `metaclass=` and call bases are skipped). Import records are one per bound name (`import a, b`, aliases, relative level, `*`) and always originate from the module entity, including imports inside functions.
- Resolver (app/graph/resolver.py): every lookup is a dict hit; the node table is iterated once to build the indexes (a test counts NodeView scans and asserts the count does not grow with repository size). `RepoGraph.resolve_node`/`add_relationship` are no longer used for linking (still used by `/query` and MCP symbol lookup). Rules: a bare name is looked up through enclosing function scopes, then the module's own definitions, imports (including re-exports through package `__init__`, `from m import *` and relative imports) and star sources; there is no cross-file guessing by name. `self.m`/`cls.m` use the enclosing class's MRO (C3, with a fallback for inconsistent hierarchies); `super().m` uses the MRO without the class itself, so it never becomes a self-loop and an external base yields no edge; `Class.m`, `mod.f`, `pkg.mod.f` and aliased forms walk modules, classes and members; `obj.m()`, `self.attr.m()`, `requests.get()` and the like are left out. Real recursion is kept. Internal imports link the module entity to the imported module or entity (the edge records the imported `names`); unknown modules become `external_module` nodes named by their dotted module path (no more `numpy as np` or `.` nodes); an unresolvable relative import creates nothing.
- One DiGraph edge exists per node pair, so the edge `type` is the highest-priority relationship (calls, inherits, defines, imports) and `kinds` lists all of them (a module that defines and calls `main` has `type: calls`, `kinds: [calls, defines]`).
- API contract: `/graph` edges gain `type` (additive; `animated` and `style` unchanged; the frontend schema marks it optional and `inferEdgeKind` falls back to the old inference without it). `/query` callers and callees now list only call edges (before, a class, a module or a subclass could appear). `/ask` fallback prompt lines use the same calls-only lists. Node names and ids change only for functions nested inside functions or methods and for members of nested classes. Everything else is unchanged.
- Read-only check on real checkouts (no vector store, nothing written): `build_graph` on psf/requests gave 915 nodes and 1952 edges in 0.6 s (defines 779, calls 713, imports 419, inherits 41), 71 external modules, no path-only module nodes and no self-loops; pallets/markupsafe 145 nodes and 215 edges; django/django 47122 nodes and 116479 edges in 17.3 s, 2933 files parsed, none skipped. The few django self-loops are real recursion (for example `intcomma`). These graphs were not stored.
- Data impact: none applied. The 6 existing pickles have no manifest and keep reporting `legacy`; they still contain the old graph (duplicate module nodes, guessed call edges). The next manual re-index of a repository rebuilds every edge, renames nested entities (their Chroma ids change and the old ids are deleted as stale), and records schema version 2, after which older manifests report `schema_mismatch`.

Remaining limitations / follow-ups:

- Strict resolution lowers call-graph recall wherever the receiver is a local variable, parameter or attribute (`client.send()`, `self.session.get()`); there is no type inference. A local variable or parameter that shadows a module-level function name still binds to the function.
- Imports inside functions bind names for the whole module (a lazy import is visible to every function in the file).
- Dotted module names are matched through the `__init__.py` package chain and the repo-relative path; two modules with the same dotted name and no distinguishing import root are treated as ambiguous and left unresolved. `sys.path` tweaks and namespace packages split across roots are not modelled.
- `__all__` is ignored for star imports, and conditional or `try/except ImportError` fallbacks bind the last import written.
- Decorators and parameter defaults are attributed to the scope of the function they appear in, not its parent.
- The frontend's module-merging and node-type heuristics are kept; they are no-ops on re-indexed graphs but still needed for the old pickles. Removing them (and the `"class"` name heuristic) should wait until all repositories are re-indexed.
- Reverse BFS (`who calls X`) now also reaches the defining module through `defines` edges, because module and scope `defines` edges exist.
- The live frontend tests (`RG_LIVE=1`) were updated but not run (they need a re-indexed repository and running servers).

Issue 8 — The Call Resolver Creates Incorrect Edges

Problem

The resolver can incorrectly bind calls such as super().save() to the current method itself or connect an external library call to an unrelated repository method with the same leaf name.

Implementation

Apply class-scoped resolution only when the receiver provides valid class context, such as self or cls.

Resolve super().method() through known inheritance relationships where possible.

Avoid leaf-name guesses for external receivers.

Prefer leaving an unresolved relationship out of the graph over creating an unsupported edge.

Replace repeated full-node scans with an indexed lookup where appropriate.

Acceptance Criteria

super().method() does not create a self-loop when a valid base-method target can be resolved.

Calls such as requests.get() do not automatically connect to an unrelated repository method named get.

Ambiguous targets are not resolved by arbitrary guessing.

Relationship resolution becomes more efficient on larger repositories.

Tests

Use table-driven Python snippets for self, cls, super(), external library calls, duplicate method names, ambiguous targets, and class bases written as Generic[T], module.Base or metaclass=ABCMeta. The extractor currently stores the raw base text.

API Contract Impact

Graph relationships may change, but the endpoint response structure should remain stable unless explicitly approved.

Data Impact

Re-index affected repositories because stored graph relationships must be rebuilt.

Issue 9 — Import Relationships Are Disconnected or Incorrect

Problem

Import relationships may originate from a path-only duplicate module node rather than the actual module entity. Relative imports, multiple imported names, and aliases may also be represented incorrectly.

Implementation

Use the actual module entity ID as the source of import relationships.

Resolve internal and relative imports to repository modules where possible.

Create relationships for each imported name and preserve aliases accurately.

Add module-to-top-level-definition relationships where required by the graph model.

Attribute module-level calls, such as main() under if __name__ == "__main__", to the module node. Today they are dropped, so entry points have no callers.

Stop naming functions nested inside methods as Class.inner, and stop adding a defines edge from the class to them. Qualify methods of nested classes with the outer class name. This moved here from Issue 15 because it changes node IDs and should share M5's single re-index.

Represent unresolved external imports without fabricating internal targets.

Revisit frontend module-merging logic after the backend representation is corrected.

Acceptance Criteria

Module entities remain connected to their imports and definitions.

Duplicate module nodes are no longer required as a consequence of the corrected backend model.

Common import forms and aliases are represented accurately.

External imports are distinguished from successfully resolved repository modules.

Tests

Test import a, b, aliases, relative imports, internal imports, external imports, top-level function definitions, module-level calls, and nested function and class naming.

API Contract Impact

Keep the graph response structure stable where possible. Any change to node identities or node types requires explicit coordination with the frontend.

Data Impact

Re-index affected repositories after the graph model changes. Update frontend normalization only after confirming the backend no longer requires the existing workaround.

Milestone M6 — Retrieval Attribution and API Correctness

Status: Planned

Issue 10 — Answers Can Have Incomplete or Incorrect Source References

Problem

Some fallback answers contain no source references or traversal paths. Source line numbers can also be off by one because parser rows start at zero while users expect one-based lines.

Implementation

Use consistent one-based line numbers in answer prompts and source references.

Populate fallback source information whenever reliable source metadata is available.

Unify question-direction detection between /debug and /ask.

Keep source references tied to verified code entities.

Acceptance Criteria

Source line numbers match their actual displayed locations.

Fallback answers include relevant sources when available.

/debug and /ask interpret the same question consistently.

Missing source information is represented honestly rather than fabricated.

Tests

Test line-number conversion, fallback sources, and a shared table of forward and reverse questions.

API Contract Impact

This changes source-line behavior. The frontend's current line normalization must be updated in a coordinated change to avoid adding one twice.

Data Impact

No persistence migration expected.

Issue 11 — /query Mislabels Callers and Callees

Problem

The endpoint may treat inheritance, definition, and other relationships as function calls. Ambiguous function names can also return an unhelpful not-found response.

Implementation

Restrict caller and callee results to actual call relationships.

Support optional additional relationship types only if explicitly required.

Handle ambiguous names by returning a documented set of candidates or a clear ambiguity response rather than selecting an arbitrary node.

Acceptance Criteria

Callers and callees correspond to call edges only.

Inheritance and definition edges are not presented as function calls.

Ambiguous names are handled consistently and transparently.

Tests

Test mixed edge types, duplicate function names, and caller-context resolution.

API Contract Impact

Candidate responses or ambiguity errors may alter the endpoint contract. Approve and document any response change before implementation.

Data Impact

No data migration expected unless the graph representation also changes.

Issue 12 — LLM Errors Are Not Handled Consistently

Problem

Gemini exceptions can surface as generic server errors, and a missing model response may produce a null answer. The Gemini client is also created for each request and the model identifier is hardcoded.

Implementation

Convert LLM failures into documented, readable error responses.

Handle missing or empty model output explicitly.

Reuse the Gemini client where supported and safe.

Move the model identifier to configuration.

Do not retry error categories indiscriminately, especially quota exhaustion.

Acceptance Criteria

LLM failures do not produce malformed success responses.

Quota exhaustion and temporary provider failures are distinguishable.

Error messages are useful without exposing credentials or internal details.

Normal successful responses remain compatible.

Tests

Use a fake LLM provider to simulate exceptions, quota errors, empty output, and successful responses.

API Contract Impact

Potentially changes error status codes or error details. Coordinate changes with frontend ApiError handling. Do not use HTTP 503 if it would incorrectly trigger existing backend-unreachable behavior without a frontend adjustment.

Data Impact

None.

Milestone M7 — Resource Limits, Refresh Behavior, and Maintenance

Status: Planned

Issue 13 — Resource Limits and Request Forgery

Problem

Repository size, file count, question length, and MCP query limits are not consistently bounded. Mutating routes also require an appropriate request-forgery assessment before use from untrusted browser contexts.

Implementation

Add documented limits on question size, MCP retrieval limits, repository size, and indexing workload as appropriate.

Consider shallow cloning where it satisfies the required workflow.

Review CSRF protections for browser-accessible mutating endpoints.

Evaluate authentication and rate limiting before exposing the backend beyond trusted local use.

Retain the existing layout=false optimization; changing its default is a separate API-contract decision.

Acceptance Criteria

Excessive inputs are rejected before expensive processing.

Resource limits are documented and tested.

Mutating routes have a protection strategy appropriate to their deployment context.

No API behavior changes without explicit approval.

Tests

Test boundary values, oversized inputs, and applicable request-forgery protections.

API Contract Impact

May introduce new validation responses. Any status-code or default-behavior changes must be approved.

Data Impact

None for the initial limit-enforcement changes.

Issue 14 — Re-indexing Does Not Refresh the Source Checkout

Problem

Re-indexing processes the existing local checkout without necessarily retrieving the latest upstream repository version. The system does not record enough version metadata to reliably tell which commit was indexed.

Implementation

Define whether re-indexing should refresh the source checkout or only reprocess existing files.

If source refreshing is approved, fetch the intended upstream revision using a safe and explicit update procedure.

Record the indexed commit SHA and indexing time.

Preserve the previous usable index if refreshing or re-indexing fails.

Acceptance Criteria

The system's re-indexing semantics are documented.

The user can identify which repository commit was indexed.

Failed refreshes do not silently replace a usable index with incomplete data.

Existing-checkout reuse behavior is unambiguous.

Tests

Mock Git operations and test successful refresh, no-change refresh, and failed refresh.

API Contract Impact

Any new status or manifest fields must be documented. Existing endpoint responses should remain stable unless a change is approved.

Data Impact

Refreshing source code and changing graph identifiers can invalidate existing indexes. Define backup and re-indexing procedures before enabling the new behavior.

Issue 15 — Smaller Correctness and Maintainability Fixes

Problem

The audit identified several smaller defects and unnecessary maintenance burdens.

Implementation

Address these individually after the higher-priority milestones:

Make GITHUB_TOKEN optional for public-repository-only operation, or integrate it safely if private-clone support is approved.

Derive graph node types from verified graph attributes instead of node-name heuristics.

Correct test-path filtering so unrelated names are not accidentally filtered.

Retrieve ChromaDB IDs without loading unnecessary documents and metadata.

Remove unused imports and duplicated dependencies after verifying they are unnecessary.

Fix import ordering in mcp_server.py.

Document or remove any dead code only after verifying its usage.

Acceptance Criteria

Each cleanup addresses a confirmed issue or approved maintenance improvement.

Existing API behavior and important repository-processing functionality remain intact.

Tests cover changes that could affect graph correctness or API behavior.

Tests

Add targeted regression tests where behavior changes. Run the complete approved backend and frontend test suites.

API Contract Impact

None expected for purely internal cleanup. Any observable changes require approval.

Data Impact

No migration expected for isolated cleanup. Node classification, naming, or graph-structure changes may require re-indexing and frontend coordination.
