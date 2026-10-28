Current Milestone: H4 (clusters and files view) verified by automated and browser checks; H5-H7 are deferred as future work by decision (2026-10-28); next is H8 polish, awaiting your signal (update this line when a milestone is approved or verified)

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

Status: Verified (see M6 Completion Evidence below; covers Issues 10, 11 and 12)

Approved decisions (2026-10-21): `/ask` `sources[].lines` becomes 1-based in place, with the frontend change in the same milestone; an ambiguous `/query` name returns 409 with a string detail; LLM quota errors return 429 and every other LLM failure 500 with a distinct readable detail (never 502-504).

M6 Completion Evidence (no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 220 tests: OK, 2 skipped (the two symlink-escape tests, as before). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (unchanged), `npm run lint` clean, `npm run build` succeeded. `data/` still holds only chromadb, graphs and repositories; the 6 pickles are untouched and no manifest or `data/tmp` was created. No live clone, `/ask`, re-index or live frontend test was run.
- New: tests/test_attribution_api.py (`/query` ambiguity, `/debug`-`/ask` direction table, LLM error mapping, MCP tools), tests/test_llm.py (`GeminiProvider` with a fake client, factory). Changed: app/rag/engine.py, app/graph/store.py, app/main.py, app/mcp_server.py, app/llm/interface.py, app/llm/gemini_provider.py, app/llm/factory.py, app/config.py (`GEMINI_MODEL`), tests/test_rag_engine.py, frontend/src/api/normalize.ts, normalize.test.ts and `__fixtures__/ask.json`.
- Issue 10: `line_range` reports 1-based `start-end` (or `None-None` when unknown) in `sources[].lines`, prompt metadata lines, module outlines and a new `Lines:` row in every code header. Stored graph rows, node ids and `/search` metadata stay 0-based (no re-index). The fallback path (no traversal) now cites a hit in `sources` and `traversed_path` (same order) only when it maps to a graph node and its code was actually added to the prompt; Chroma-only hits, hits dropped by the budget and the no-graph case are not cited. `question_direction` in rag/engine.py is shared by `/ask` and `/debug`: the old `/ask` regex plus `uses of`, `usages of`, `impact`, `affected by`, `dependents of` and `what/who/which ... depends on` for reverse, with the `execution flow`/`call flow`/`trace`/`how does` forward override. Bare `depend on` no longer counts, so "what does X depend on" is forward. Frontend: `parseLineRange` no longer adds 1 (its `/ask` input is already 1-based); `toSearchHits` keeps its +1.
- Issue 11: `RepoGraph.find_symbols` returns every match without guessing (exact node id, exact `name_index` name, then a dotted suffix such as `Inner.go` -> `Outer.Inner.go`). `/query` returns 404 for none, the unchanged payload for one match, and 409 with a string detail for several. The detail lists at most 10 matches as repo-relative `file line N` (absolute server paths are not exposed) and the total. The MCP trace and callers tools return `{error, candidates}` with node ids on ambiguity.
- Issue 12: `LLMError` subclasses (`LLMQuotaExceeded`, `LLMUnavailable`, `LLMEmptyResponse`, `LLMNotConfigured`) carry fixed safe messages. `GeminiProvider` maps 429 to quota (not retried), 401/403 to not configured (not retried), other client errors to a generic error (not retried), and `ServerError`/transport errors to unavailable after 3 attempts. An empty or blank model reply raises `LLMEmptyResponse` (the engine also guards other providers). `GEMINI_MODEL` (default `gemini-3-flash-preview`) replaces the hardcoded model, and `get_llm_provider` keeps one provider per process. `main.py` turns an `LLMError` into 429 (quota) or 500 with `{"detail": message}`; the MCP `repo_ask` returns `{"error": message}`.
- API contract (approved): `/ask` `lines` is 1-based; fallback answers can include `sources`/`traversed_path`; `/debug` direction now matches `/ask`; `/query` accepts a node id and answers 409 for an ambiguous name (before, it picked a node or answered 404); `/ask` LLM failures are 429/500 with string details (before, a bare 500, or `answer: null`). The frontend needed no schema change; its bare-500 rewrite in `askQuestion` stays for older backends.
- Data impact: none. No re-index; existing pickles and Chroma collections are unchanged.

Remaining limitations / follow-ups:

- A name shared by several files with the same qualified name (for example two `util.py` modules) can only be disambiguated by node id, and ids are absolute paths available from `/graph`; there is no repo-relative id syntax.
- `resolve_node` is no longer used by `/query` or MCP; it remains for the legacy `add_relationship` and its test (Issue 15 cleanup).
- `/ask` `lines` 1-based while `/search` metadata and node ids stay 0-based, so the two endpoints still disagree by one; the frontend converts only the `/search` side.
- The `GeminiProvider` was tested against a fake client only; real error shapes (`ClientError.code`) were checked against the installed google-genai source, not a live call.
- The frontend does not special-case 429 or the 409 `/query` detail; both show the backend's string as a `client` error.
- Importing `app.mcp_server` in the test process changes log formatting on the console (cosmetic).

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

Status: Verified. Split into M7a (Issue 13), M7b (Issue 15) and M7c (Issue 14), each verified and followed by an approval stop.

Approved decisions (2026-10-21): order 13, 15, 14; `/index?refresh=true` is opt-in (default `/index` and the `/clone` reuse path never touch git); request forgery is handled with Origin and Host checks; repo size is handled by a shallow clone plus index caps. Approving the plan also approved the M7b change of `/graph` returning the stored node `type` instead of the name heuristic.

M7a Completion Evidence (Issue 13; no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 244 tests: OK, 2 skipped (the two symlink-escape tests, as before; was 220). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (unchanged), `npm run lint` clean, `npm run build` succeeded. `data/` still holds only chromadb, graphs and repositories; the 6 pickles are untouched and no manifest or `data/tmp` was created. No live clone, `/ask`, re-index or live frontend test was run.
- New: tests/test_limits.py, tests/test_request_forgery.py. Changed: app/config.py, app/main.py, app/parser/pipeline.py, app/github/sync.py, app/mcp_server.py, tests/harness.py (adds `testserver` to `ALLOWED_HOSTS`), tests/test_sync.py and tests/test_api.py (their `clone_from` fakes accept `depth`).
- Limits (env-overridable, `config.py`): `MAX_QUESTION_CHARS` 2000 (`/ask`, `/debug`, `/search`, MCP `repo_ask` and `repo_search_symbols`), `MAX_SYMBOL_CHARS` 300 (`/query`), `MCP_MAX_SEARCH_RESULTS` 20 (MCP `limit` is clamped to 1..20), `INDEX_MAX_FILES` 20000, `INDEX_MAX_TOTAL_BYTES` 100 MB. Text over the limit, or empty on `/ask`, `/search`, `/query`, gets a 400 with a string detail before any search or LLM call (`/debug` still allows an empty question). The MCP tools return `{error}`.
- Indexing caps: `pipeline.check_workload` walks the checkout (same exclusions as indexing) and raises `IndexLimitExceeded` before anything is parsed, so no manifest, vector or pickle write happens and the previous index stays. `/clone` and `/index` answer 413 with a string detail; a cloned checkout over the cap is kept (never deleted) but not indexed.
- Clone: `Repo.clone_from(..., depth=1)`. New checkouts are shallow; `get_commit_sha` still works. Existing checkouts are unchanged.
- Request forgery: a middleware in `main.py` returns 400 when the Host (port stripped, IPv6 brackets handled) is not in `ALLOWED_HOSTS` (DNS rebinding) and 403 when a non-GET/HEAD/OPTIONS request carries an `Origin` outside `ALLOWED_ORIGINS` (including `null`). A request with no Origin (curl, scripts) is allowed. Defaults: localhost and 127.0.0.1 on ports 5173-5175. CORS uses the same origin list (5175 is new). Both lists are read per request. The Vite proxy keeps the browser's Origin and rewrites Host to 127.0.0.1:8000, so the frontend needed no change.
- API contract: new 400 (text bounds, empty `/ask`, `/search`, `/query` input; bad Host), 403 (foreign Origin on a mutating request) and 413 (repo over the caps). There are no 502-504 responses and valid requests are unchanged. The frontend shows all of these as `client` errors with the backend's string.
- Data impact: none. No re-index or migration.

Remaining limitations / follow-ups:

- No authentication or rate limiting: the backend is still for trusted local use. Any local process can call it, and a client that omits Origin is not a browser attack.
- Bounds count characters, not tokens. The caps do not limit a single huge `ask`-time Chroma query or the total size of the pickle.
- `INDEX_MAX_FILES`/`INDEX_MAX_TOTAL_BYTES` are first-pass defaults; django (about 2.9k files) fits with room to spare, but they were not tuned against larger repositories.
- There is no limit on repository size before cloning (no GitHub API pre-check, not approved); only the shallow clone reduces the download.
- The caps are checked once per request; the lock from M2 still only coordinates one process.

M7b Completion Evidence (Issue 15; no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 248 tests: OK, 2 skipped (the two symlink-escape tests). `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (unchanged), `npm run lint` clean, `npm run build` succeeded. The real `data/` has the same 6 pickles; no data was deleted or migrated. No live clone, `/ask`, re-index or live frontend test was run by me.
- Flaky check, reported honestly: the first full run of this milestone failed `test_full_flow_leaves_real_data_untouched` (a `data/chromadb` mtime changed). A uvicorn `--reload` and four MCP servers were running, and a new `data/graphs/django_django.manifest.json` appeared during the runs, so someone was indexing django through the live backend. The tests only write to temp directories; the immediate rerun passed. This is the known false-fail from M0: stop the live backend before the final verification run.
- New: tests/test_cleanups.py (13 tests). Changed: app/config.py, app/main.py, app/rag/engine.py, app/mcp_server.py, app/graph/store.py, app/graph/manifest.py, frontend/src/api/normalize.ts (comment only), tests/test_graph_store.py, tests/test_rag_engine.py, tests/test_resolver.py.
- `GITHUB_TOKEN` is optional: `config.TOKEN` is `None` without it and nothing else reads it. Only public repositories can be cloned (private clones are not implemented). The harness still sets a dummy value, which is harmless.
- `/graph` node `data.type` is now the stored type (`module`, `function_definition`, `class_definition`, `external_module`) instead of the name heuristic that turned any name containing "class" into `class` (so `get_class_name` and `Widget.test_subclass_types` were mislabeled). This is the approved contract change. The frontend `nodeKind` already mapped the stored values; its legacy `'class'` case stays for older backends, and only its comment changed. The frontend fixtures were not edited.
- Test paths: `engine.is_test_path(file, repo_root)` matches a `test`/`tests` directory, `test_*.py`, `*_test.py` and `conftest.py` on the path relative to the checkout. `resolve_seed_node` takes an optional `repo_root` (passed by `/ask` and `/debug` from `checkout_path`) and checks the node's `file` instead of the node id. Before, `"/tests/" in node_id` penalized every node of a checkout sitting below a `tests/` folder and missed `test_*.py` and `test/`. Without `repo_root` the whole path is inspected. This can change which node `/ask` picks as the seed for test files (the penalty is the same 0.2).
- MCP: the `sys.path` insert now comes before all `app.*` imports. `repo_clone` returns `{error}` for an invalid URL, an existing checkout, a non-git folder or a failed clone instead of raising (an existing checkout was an exception before).
- Dead code removed: `RepoGraph.resolve_node` and `RepoGraph.add_relationship` (the guessing resolver, unused since M5/M6; only tests called them). Their four unit tests were removed, `make_graph` in test_rag_engine.py adds edges directly, and the "linking must not use resolve_node" guard in test_resolver.py was dropped because the method no longer exists. They are methods, so existing pickles still load. Unused import removed: `os` in graph/manifest.py (an AST scan of `app/` found no other).
- Not changed: ChromaDB ID retrieval already uses `include=[]` (M4). `requirements.txt` has no duplicates to remove. The frontend module-merging and `'class'` workarounds stay until all repositories are re-indexed.
- API contract: only the `/graph` node type values above (approved). Status codes are unchanged.
- Data impact: none. No re-index; pickles, manifests and Chroma collections are untouched.

Remaining limitations / follow-ups:

- The test-path rule is still a filename heuristic: it will not catch tests kept elsewhere (for example `spec/`), and a real module named `test_utils.py` is penalized.
- Other callers of `resolve_seed_node` that omit `repo_root` fall back to the whole path.
- Older pickled graphs still contain the old module-merging quirks (re-index to fix; not done here).

M7c Completion Evidence (Issue 14; no commit made, nothing staged)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 266 tests: OK, 2 skipped (the two symlink-escape tests), and the same result on a second consecutive run. `venv/Scripts/python -m compileall app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (unchanged), `npm run lint` clean, `npm run build` succeeded. No real git fetch, clone, `/ask`, re-index or live frontend test was run by me; the refresh tests use a fake `Repo`.
- Flaky check, reported honestly: one full run failed `test_full_flow_leaves_real_data_untouched`. The live backend was indexing django at the time (`data/graphs/django_django.pickle` and `.manifest.json` appeared at 13:26-13:37 while I worked; my tests only write to temp directories). Two reruns passed. Stop the live backend before a final verification run.
- The other failure in that run was mine: `test_api_manifest` asserted the exact `/index` keys; it now expects `commit_sha` as well (renamed `test_index_response_only_gains_commit_sha_and_manifest_written`).
- New: tests/test_refresh.py (18 tests). Changed: app/github/sync.py, app/main.py, app/parser/pipeline.py, app/graph/manifest.py, tests/test_api_manifest.py.
- Semantics (documented): re-indexing reprocesses the local checkout. Plain `POST /repos/{owner}/{repo}/index`, `/clone` reuse of an existing checkout and the MCP server never touch git. Only `POST /repos/{owner}/{repo}/index?refresh=true` refreshes the source first. The manifest `commit_sha` and the response `commit_sha` say which commit was indexed (HEAD of the local checkout).
- Refresh (`sync.refresh_checkout`, under the same per-repo lock as clone and index): it refuses with 409 when `origin` is not `https://github.com/{owner}/{repo}` (`.git`, trailing slash and case ignored) or tracked files are modified (untracked files do not block); it never discards local work. It runs `git fetch origin HEAD` (adding `--depth=1` only when `.git/shallow` exists, so full checkouts stay full), reads `FETCH_HEAD`, and runs `git reset --hard <sha>` only when that differs from the current HEAD. A failed fetch or reset is a 500 with a sanitized string detail and the pickle, manifest and vectors stay as they were (a failed fetch also leaves the checkout unchanged). An unreadable checkout is also 500. It follows the remote's default-branch HEAD and resets the currently checked-out branch to it.
- Rollback: if indexing fails after the checkout moved (any error, including the 413 caps), the checkout is reset to the previous SHA so it matches the still-stored index; a failed rollback is logged and never hides the original error. If nothing moved there is nothing to roll back.
- Manifest: new additive field `refreshed_from` (the previous SHA when a refresh moved the checkout, otherwise null). `commit_sha` and `completed_at` were already recorded in M4.
- API contract: `POST /index` always returns an extra `commit_sha` (HEAD of the local checkout, null if it cannot be read) and, only with `refresh=true`, `refresh: {previous, current, changed}`. New optional query parameter `refresh` (an invalid value is the usual 422). New 409/500 responses only for `refresh=true`. The frontend zod schema strips unknown keys and does not send the parameter. No 502-504.
- Data impact: none applied. Nothing was refreshed or re-indexed. Using `refresh=true` on a real repository changes its checkout and rebuilds its graph and vectors (stale vectors are deleted, node ids change for edited files); a shallow checkout stays shallow.

Remaining limitations / follow-ups:

- The frontend has no refresh control; the parameter is only reachable through the API.
- The hard reset removes files deleted upstream; tracked-file edits are refused, ignored and untracked files are left alone.
- Rollback relies on the old commit's objects still being in the object store; a shallow checkout may lose them after git garbage collection.
- A crash between the reset and the manifest write leaves the checkout ahead of the stored index; re-run `/index` to repair (the manifest reports `incomplete` once indexing has started).
- The fetch uses the machine's git credentials and network and has no timeout.
- The lock coordinates one process only (as in M2).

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

Hackathon Roadmap (Interactive Codebase Architecture & AST Explorer)

Source plan: docs/hackathon-roadmap.md (requirement audit, design principles and the full H0-H8 roadmap). Decisions (2026-10-23): keep the new /index and /graph defaults; churn history is an opt-in deepen; good-first-issue ranking is offline first; python-multipart and a frontend syntax highlighter are allowed options to confirm before install; no Louvain.

Milestones: H0 Baseline repair (Verified), H1 Code exploration backend: metrics, /source, /node (Verified), H2 Code exploration frontend: Code tab, metrics, path search (Verified), H3 Directory tree, zip ingestion skipped (Verified, automated checks only), H4 Atlas clusters and files view (Verified 2026-10-28), H5 Circular import detection (Deferred, future work), H6 Churn and health scoring (Deferred, future work), H7 Blast radius and onboarding pathfinder (Deferred, future work), H8 End-to-end polish (Planned, next).

Milestone H0 - Baseline Repair

Status: Verified

Problem

app/main.py carried uncommitted default flips: POST /repos/{owner}/{repo}/index defaulted to refresh=True and GET /repos/{owner}/{repo}/graph defaulted to layout=False. With them, 42 of 266 backend tests failed (every test that posted /index without a parameter reached refresh_checkout on a checkout with no real origin), and CLAUDE.md and this document still described the old defaults.

Implementation

The flips are kept as approved contract changes. Tests that exercise indexing without caring about git now post /index?refresh=false. test_refresh.py pins the new defaults. The stale docstring on index_repo_endpoint was removed. CLAUDE.md describes the new defaults.

Affected files: app/main.py, CLAUDE.md, docs/backend-improvements.md, tests/test_api.py, test_api_manifest.py, test_attribution_api.py, test_cleanups.py, test_concurrency.py, test_harness.py, test_limits.py, test_request_forgery.py, test_refresh.py.

Acceptance criteria: the full suite passes; the defaults are pinned by tests; the docs match the code.

API contract impact (approved): a plain POST /index now fetches origin HEAD and resets the checkout (409 for a foreign origin or modified tracked files, 500 for a failed fetch or reset), and the response carries refresh: {previous, current, changed}. The frontend Re-index button sends no parameter, so it now refreshes the checkout. GET /graph without a parameter returns the spiral seed; the frontend already sends layout=false.

Data impact: none applied. A re-index through the default now changes the checkout and rebuilds the graph and vectors; a checkout without an origin (future zip uploads, H3) must skip the refresh instead of answering 409.

H0 Completion Evidence (nothing committed)

- Baseline before changes: `venv/Scripts/python -m unittest discover -s tests` ran 266 tests with 28 failures and 14 errors.
- After changes: the same command ran 270 tests, OK, 2 skipped (the symlink-escape tests). `venv/Scripts/python -m compileall -q app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (unchanged).
- New tests: test_plain_index_refreshes_by_default, test_plain_index_is_refused_for_a_foreign_origin, test_graph_layout_defaults_to_the_cheap_spiral, test_graph_layout_true_runs_spring_layout. test_default_index_and_clone_reuse_never_touch_git became test_explicit_refresh_false_and_clone_reuse_never_touch_git.

Remaining limitations / follow-ups:

- The frontend Re-index button shows a 409 from a refused refresh as a generic client error; it has no refresh toggle.
- Clones are still shallow, so a refresh keeps them shallow and no history is available until H6.

Milestone H1 - Code Exploration, Backend

Status: Verified (see H1 Completion Evidence at the end of this milestone)

Scope: Pass tier requirements F3a, F3b, F3c and the backend half of F3d (see docs/hackathon-roadmap.md).

Problem

The backend can neither serve a file's source nor report token counts or cyclomatic complexity, so no code exploration panel is possible. /graph carries no repo-relative file, end line or metrics, and /graph has no node-detail endpoint for imports with their imported names.

Implementation

- New app/parser/metrics.py: cyclomatic complexity (1 plus if/elif, for, while, except, boolean operators, conditional expressions, comprehension filters and match cases; nested definitions are excluded from their parent), tree-sitter leaf token count excluding comments, and non-blank LOC.
- app/parser/extractor.py attaches a metrics dict to every entity; the module entity also carries file totals, maximum complexity and import count.
- GET /repos/{owner}/{repo}/source?path=<repo-relative> returns {path, language, content, lines, truncated}. It reads from the checkout through checkout_path with the realpath containment check from pipeline._inside and a size cap; invalid input is 400 and a missing file is 404, both with string details.
- GET /repos/{owner}/{repo}/node?id=<node id> returns {id, name, type, file, start_line, end_line, metrics, imports: [{target, names}], imported_by, callers, callees}, reusing display_path, get_callers and get_callees. Lines are 1-based.
- /graph nodes gain optional data.file, data.end_line and data.metrics.
- GRAPH_SCHEMA_VERSION becomes 3.
- app/graph/vector_store.py must keep the metrics dict out of Chroma metadata (Chroma accepts only scalar values), either by excluding it or by flattening it.

Affected files (to verify before implementation): app/parser/extractor.py, app/parser/metrics.py (new), app/graph/store.py, app/graph/vector_store.py, app/main.py, app/config.py (source size cap), tests/harness.py, plus new tests/test_metrics.py and tests/test_source_api.py.

Acceptance criteria

- Complexity, token and LOC values match hand-computed expectations for a table of Python snippets, including nested functions, comprehensions, boolean chains and match statements.
- /source returns the exact file content for a valid path and refuses absolute paths, .., encoded separators, files outside the checkout, symlink escapes and oversized files without reading outside the checkout.
- /node answers 404 for an unknown id and returns callers, callees and imports with names for a known one.
- /graph keeps its existing fields; the new fields are optional and the frontend schema tests still pass.
- Indexing still succeeds with metrics present (the vector upsert is not rejected).

Tests

- tests/test_metrics.py: table-driven snippets for complexity, tokens and LOC.
- tests/test_source_api.py: valid read, traversal and containment cases, size cap, missing file, invalid repo ids.
- /node payload, ambiguity and unknown id; /graph additive fields; the vector store receives scalar-only metadata.
- Full backend suite and frontend suite (an API response shape changes).

API contract impact

Two new GET endpoints and three optional /graph node fields. No status codes of existing endpoints change.

Data impact

GRAPH_SCHEMA_VERSION 3 makes existing manifests report schema_mismatch and existing pickles carry no metrics until each repository is re-indexed. Re-indexing also rewrites the Chroma ids for changed entities. Ask for approval and explain the consequences before re-indexing any real repository; measure the indexing time added on a large repository such as django.

H1 Completion Evidence (nothing staged or committed)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 323 tests: OK, 5 skipped (the two earlier symlink-escape tests and three new symlink tests; symlinks are unavailable for this Windows user). `venv/Scripts/python -m compileall -q app` succeeded. `cd frontend && npm test`: 123 passed, 28 skipped (unchanged). Lint and build were not rerun because no frontend file changed. No live clone, `/ask`, re-index or live frontend test was run. The real `data/` was not written by me (the 13 pickles/manifests and the empty `data/tmp` predate this work; the newest is from 02:27).
- New: app/parser/metrics.py, app/github/source_files.py, tests/test_metrics.py (17), tests/test_source_api.py (18), tests/test_node_api.py (17). Changed: app/parser/extractor.py, app/graph/store.py (`GRAPH_SCHEMA_VERSION = 3`, `node_detail`), app/graph/vector_store.py, app/main.py, app/config.py (`SOURCE_MAX_BYTES`), tests/test_api.py, test_graph_store.py, test_vector_store.py (updated deliberately: `/graph` node data keys, schema value, scalar-metadata test).
- Metrics: computed inside the extractor's existing single traversal (`MetricsTracker`), stored on every entity as `metrics`. `complexity` is 1 plus `if`, `elif`, `for` (incl. `async for`), `while`, `except`/`except*`, each `and`/`or`, conditional expressions, comprehension `if` filters (so a `case ... if guard` counts twice) and `case` clauses; nested functions and classes are excluded from their parent, lambdas are not. `tokens` is the count of non-zero-width tree-sitter leaf nodes without comments (a string is its start, content and end leaves, so `''` is 2 tokens); nested definitions count towards the parent's tokens and LOC. `loc` is the number of non-blank lines (comment lines count). A module also carries `total_complexity` (sum over all entities of the file), `max_complexity` and `imports` (number of imported names). Metrics are scalar ints.
- Accuracy and cost, measured read-only (nothing stored): the first design (a separate walk per entity) took 28.6 s on django against 12.0 s without metrics, so it was replaced by the single-pass tracker. The final version was checked against that per-entity reference on every entity of the real fastapi and django checkouts: 53,703 entities, 0 mismatches. `build_graph` on django (47,122 nodes, 2,933 files) now takes 13.1 s, about 1 s more than without metrics. Metrics add about 0.8 MB to a django pickle (46,906 entities). Vector embedding time is unchanged (metrics are kept out of Chroma).
- `GET /repos/{owner}/{repo}/source?path=`: returns `{path, language, content, lines, truncated}` read from the checkout. A path must be non-empty, repo-relative, `/`-separated, without `\`, `:`, NUL, a leading `/`, or empty, `.` or `..` components; any component equal to `.git` (also `.GIT`, `.git.`) is refused. Percent-encoded forms are decoded first and then fail the same rules. The real path must stay inside the checkout (symlink escapes, including links into `.git`, are refused, checked again on the resolved path). Errors are string details: 400 unsafe path, invalid repo or text over `MAX_QUESTION_CHARS`; 404 missing repo, file or a directory; 415 binary file (NUL in the first 8 KiB). Files over `SOURCE_MAX_BYTES` (1 MiB, env-overridable) are returned cut at the last line break within the cap with `truncated: true` (this reads "refuses oversized files" as "never reads past the cap"). Invalid UTF-8 is replaced, not fatal. `language` comes from a small extension table (otherwise `text`).
- `GET /repos/{owner}/{repo}/node?id=`: resolves with `find_symbols` (an exact node id wins; a name works too; 404 `Node not found` for none, 409 with the usual candidate list for several; 404 for an unindexed repo; 400 for empty or over-long input). It returns `{id, name, type, file, start_line, end_line, metrics, imports, imported_by, callers, callees}` with 1-based lines and repo-relative `file` (and module `name`). `imports` is `[{target, name, names}]` (`target` is the node id, `names` the imported names), `imported_by` is `[{source, name, names}]`, `callers`/`callees` are `[{id, name}]` (calls edges only, as in `/query`), each sorted by name. External modules have `file`, lines and `metrics` as null. Graphs indexed before this milestone return `metrics: null`.
- `/graph` node `data` gains `file` (repo-relative), `end_line` (1-based, inclusive) and `metrics`; each is omitted when unknown (external modules keep `{label, type}`; a pickle without metrics has no `metrics`). The frontend zod schema strips unknown keys, so no frontend change was needed.
- API contract: two new GET endpoints, one new status (415 on `/source`) and the three optional `/graph` fields. No existing status code or field changed. The shapes `[{id, name}]` and the extra `name` on imports go slightly beyond the roadmap sketch (`[{target, names}]`) so a client can render and navigate without extra lookups.
- Data impact: none applied. `GRAPH_SCHEMA_VERSION` is 3, so every existing manifest (django, flask, `mm-887/repo`, `mm-887/repograph`) will report `schema_mismatch` in `/debug` and every pickle lacks metrics until that repository is re-indexed. A re-index rebuilds the graph, rewrites vectors for changed ids and, with the default `refresh=true`, also fetches and resets the checkout; use `?refresh=false` to reprocess the local checkout only. I did not re-index anything; re-indexing needs your approval.

Remaining limitations / follow-ups:

- Node ids and the existing `/graph` node `label` for modules are still absolute server paths; the new `file`, `name` and `/node` fields are repo-relative. Ids cannot be made relative without a re-id of the graph.
- Complexity ignores `try`/`with`/`assert`/`finally` (not decision points under the stated rule), counts a lambda's branches in its enclosing function, and counts a class body separately from its methods, so a class's `complexity` is usually 1.
- Tokens are tree-sitter leaves, not an LLM tokenizer count, and a decorated function's decorator tokens belong to the enclosing scope (the decorator sits outside the `function_definition` node).
- A `nameless` ERROR-recovered definition is not an entity, so its branches count towards the enclosing entity.
- `/source` serves any non-binary file in the checkout (except `.git`), not only indexed Python files; there is no per-extension allow-list.
- The pickle grows by about 17 bytes per entity on average (0.8 MB on django); `/graph` payloads grow by the `metrics` objects.

Milestone H2 - Code Exploration, Frontend

Status: Verified

Scope: Pass tier requirements F3a (code viewer with file contents), the display half of F3b and F3c (tokens, complexity, LOC), F3d (imports with names) and F4b (find files by path) (see docs/hackathon-roadmap.md). It consumes the endpoints and fields added in H1; no backend change is planned.

Problem

The frontend cannot show code. The Inspector lists label, kind, file:line, degrees and neighbours only. The H1 data (GET /source, GET /node, and the optional file, end_line and metrics fields on /graph nodes) is stripped by the zod schemas or never requested, so tokens, complexity, LOC and imported names never reach the UI. Module nodes are searchable by basename but not by path or directory.

Implementation

- frontend/src/api/schemas.ts: zod schemas for /source (path, language, content, lines, truncated) and /node (id, name, type, file, start_line, end_line, metrics, imports, imported_by, callers, callees); optional data.file, data.end_line and data.metrics on graph nodes. Every new field is optional so old backends and fixtures still parse.
- frontend/src/api/endpoints.ts and hooks.ts: getSource and getNode with TanStack Query hooks. 400, 404, 409 and 415 arrive as client or not_found ApiErrors with the backend's string detail; the UI shows that string.
- Inspector Code tab (new component under components/graph/): fetches /source for the selected node's file, scrolls to and highlights the node's start-end lines (1-based, inclusive), shows tokens, complexity, LOC and imports with their names from /node, and a notice when truncated is true. Side-by-side with the graph on lg, bottom sheet below sm, as the Inspector already is. A graph indexed before schema 3 has no metrics: the tab shows the code and an explicit "re-index to see metrics" state instead of zeros.
- Optional lazily loaded syntax highlighter. The package is confirmed with the user before anything is installed, and it is added to optimizeDeps.include in vite.config.ts (otherwise the dev server re-optimizes and force-reloads, wiping the conversation). A plain pre element is the fallback.
- Search by file path: extend createSearch in frontend/src/graph/model.ts and the results in GraphOverlays.tsx so module nodes match on repo-relative path and directory, not only basename. Keep the sigma rules: no nodeReducer, edgeReducer or when:/value functions; selection and highlight go through setNodesState/setEdgesState and useGraphUi.
- New fixtures for /source and /node captured from the real backend, which needs a repository re-indexed with schema 3 (see Data impact).

Affected files (to verify before implementation): frontend/src/api/{schemas,endpoints,hooks,normalize}.ts and src/api/__fixtures__, frontend/src/graph/model.ts, frontend/src/store/useGraphUi.ts, frontend/src/components/graph/{Inspector,GraphOverlays}.tsx, frontend/vite.config.ts, a new code-panel component, and tests next to each (schemas.test.ts, model.test.ts, new component tests).

Acceptance criteria

- Selecting a node opens its file with the node's lines highlighted and scrolled into view; the content equals the /source response.
- Tokens, complexity and LOC render for a node, and a module also shows its file totals and import count; imports show the imported names.
- A graph without metrics, a truncated file, a binary file (415), a missing file (404) and a failed request each show a readable state and never break the Inspector.
- Searching a path or directory finds module nodes and centers the graph on the one chosen; basename and symbol search behave as before.
- All new zod fields are optional, existing fixtures still parse, and the existing 123 passing frontend tests still pass.
- The graph keeps declarative sigma styles; the layouts work on desktop and below lg and sm.

Tests

- Schema tests for /source and /node against fixtures captured from the real backend, and for graph nodes with and without the new fields.
- model.test.ts cases for file-path and directory search (module nodes, ranking, no match).
- Component tests for the Code tab states: loading, success with highlighted lines, truncated, error, no metrics.
- cd frontend && npm test && npm run lint && npm run build. Live tests (RG_LIVE=1) only when requested and when the servers are running.

API contract impact

None on the backend. The frontend starts calling two existing GET endpoints and reads three optional /graph node fields.

Data impact

None applied by the code. Capturing real fixtures and seeing metrics in the UI needs a repository indexed with GRAPH_SCHEMA_VERSION 3; the existing manifests report schema_mismatch until then. Ask for approval and explain the consequences (graph and vector rebuild; the default refresh=true also resets the checkout, ?refresh=false does not) before re-indexing any real repository.

H2 Completion Evidence (nothing staged or committed)

- Commands (from frontend/): `npm test`: 148 passed, 28 skipped (was 123 passed, 28 skipped; 25 new tests). `npm run lint`: no errors. `npm run build` (tsc then vite build): succeeded. Backend suite not rerun (no backend file changed). No live test, re-index, clone or `/ask` was run, and the real `data/` was not touched.
- New: `components/graph/CodePanel.tsx` (Code tab: metrics, imports with names, code view), `graph/codeView.ts` (`sourceErrorMessage`, `lineWindow`), `components/graph/CodePanel.test.tsx` (14), fixtures `source.json`, `node.json`, `node_module.json`. Changed: `api/{schemas,endpoints,hooks,index}.ts` (`getSource`, `getNodeDetail`, `useSource`, `useNodeDetail`, optional `file`/`end_line`/`metrics` on graph nodes), `graph/model.ts` (`NodeAttrs.endLine` and `metrics`; `createSearch` matches module paths), `components/graph/{Inspector,SigmaGraph}.tsx` (Relationships/Code tabs; owner and repo passed down), `api/schemas.test.ts`, `graph/model.test.ts`.
- Behaviour: the Inspector has Relationships and Code tabs. Code shows tokens, complexity and lines (a module also total and max complexity and import count), the imports with names (click to focus the node), and the `/source` text with the node's 1-based lines highlighted and scrolled into view. Files over 3000 lines render a window of 400 lines around the node with a "Show the whole file" button. Truncated files show a notice; a graph without metrics shows "Re-index the repository" instead of zeros; 415, 404 and other failures show a readable message; externals show a notice and make no request. The panel is `lg:w-136` wide on the Code tab, `sm:w-96` on sm and a bottom sheet below sm, as before. Path search: module nodes match on repo-relative path or directory, ranked after every label match; symbols do not match by their file's path.
- Sigma: no reducers or `when:` styles were added; selection still goes through `useGraphUi.focus`.
- Not done, needs your decision: (1) no syntax highlighter was installed (confirmation required); the code view is plain text and the roadmap's plain-`pre` fallback applies, so `optimizeDeps.include` is unchanged. (2) The three fixtures were written by hand from the documented H1 shapes, not captured from the backend, because capturing needs a repository re-indexed with schema 3 (needs your approval). `schemas.test.ts` says so; replace them after a re-index. (3) Component tests use `renderToStaticMarkup` (no testing library is installed), so scrolling and tab clicks are not exercised by tests, and nothing was checked in a browser.

Status: Verified (automated checks only; manual browser check pending a re-indexed repository).

Milestone H3 - Directory Tree (zip ingestion skipped)

Status: Verified (automated checks only; manual browser check pending a re-indexed repository)

Decision (2026-10-28): zip ingestion (F1b) is skipped because the PS lists it as optional ("URL / zip"). No POST /repos/upload, no zipfile extraction, no python-multipart, no manifest source field and no no-origin refresh handling. Only the directory tree remains from the original H3.

Scope: Pass tier F1c (parse directory tree into an indexed structure) and a second navigation path into the code viewer (F3a).

Problem

No folder structure exists anywhere: the app only has the graph, and folders are not nodes. There is no endpoint that lists indexed files, so the frontend cannot show a file explorer and cannot group files by folder from the server's point of view.

Implementation

- Backend: GET /repos/{owner}/{repo}/tree. Validates the repo id like every route, loads the graph with get_graph (404 "Repo not found" if not cloned/indexed) and builds a nested tree from the module entities of the stored graph (file paths via display_path, so repo-relative and `/`-separated). Files: `{name, path, type: "file", node_id, metrics}`; folders: `{name, path, type: "dir", children, rollup}` with rollup `{files, loc, tokens, total_complexity, max_complexity}` summed over descendants. Children sorted folders first, then by name. Only indexed Python files are listed (not every file in the checkout); skipped files from the manifest are not included. Pure helper in app/graph/store.py or a new app/graph/tree.py; read route, no repo lock.
- Graphs indexed before schema 3 have no metrics: files carry `metrics: null` and rollups are 0 or omitted; the response still works.
- Frontend: zod schema for /tree (all new fields optional), getTree endpoint and useTree hook, a collapsible FileTree component. Clicking a file calls useGraphUi.focus on its module node and opens the Inspector Code tab. Clicking a folder highlights its files through useGraphUi.highlight (no sigma reducers). A complexity badge per file. Tree is a left panel on lg and a tab/sheet below lg, following the existing responsive pattern.
- CLAUDE.md gets a short note once verified.

Affected files (to verify before implementation): app/main.py, app/graph/store.py (or new app/graph/tree.py), tests/test_tree_api.py (new), frontend/src/api/{schemas,endpoints,hooks,index}.ts, src/api/__fixtures__/tree.json, new components/graph/FileTree.tsx and its test, src/store/useGraphUi.ts, the layout components that host the graph panels.

Acceptance criteria

- /tree returns the nested structure for an indexed repo with correct per-folder rollups; 404 for an unindexed repo; 400 for an invalid repo id.
- Paths are repo-relative with `/`; no absolute server paths leak.
- A graph without metrics still returns a tree (null metrics).
- Clicking a file focuses its module node and opens the Code tab; clicking a folder highlights its files; the tree works on desktop and below lg.
- No existing endpoint, status code or field changes; existing tests keep passing.

Tests

- tests/test_tree_api.py: nested structure, ordering, rollup arithmetic, root-level files, no-metrics graph, 404, invalid repo id, no absolute paths.
- Frontend: schema test against a fixture, FileTree component tests (render, expand/collapse state, badges), and the existing suites. Commands: `venv/Scripts/python -m unittest discover -s tests -v`, `python -m compileall app`, `cd frontend && npm test && npm run lint && npm run build`.

API contract impact

One new GET endpoint. No change to existing endpoints.

Data impact

None. It reads the existing pickle. Metrics in the tree need a schema 3 index (already pending from H1); nothing is re-indexed without your approval.

H3 Completion Evidence (nothing staged or committed)

- Commands: `venv/Scripts/python -m unittest discover -s tests` ran 333 tests: OK, 5 skipped (the same symlink skips as before; was 323, so 10 new). `venv/Scripts/python -m compileall -q app` succeeded. From frontend/: `npm test` 164 passed, 28 skipped (148 passed after H2); `npm run lint` no errors; `npm run build` succeeded. No live test, clone, re-index or `/ask` was run, and the real `data/` was not touched.
- New: app/graph/tree.py (`build_tree`), tests/test_tree_api.py (10), frontend/src/graph/fileTree.ts, frontend/src/components/graph/FileTree.tsx, FileTree.test.tsx (helpers, rows, badge and store actions; schema cases are in schemas.test.ts), fixture api/__fixtures__/tree.json. Changed: app/main.py (`GET /repos/{owner}/{repo}/tree`), frontend api/{schemas,endpoints,hooks,index}.ts, api/schemas.test.ts, store/useGraphUi.ts, components/graph/{Inspector,SigmaGraph}.tsx.
- `GET /repos/{owner}/{repo}/tree`: validates the repo id (400 string detail), loads the stored graph (404 `Repo not found` when none), no repo lock, no re-index. Returns the root folder `{name: repo, path: "", type: "dir", rollup, children}`. Files are `{name, path, type: "file", node_id, metrics}` (one per module entity with a file, `metrics` null for graphs indexed before schema 3); folders are `{name, path, type: "dir", rollup, children}` with rollup `{files, loc, tokens, total_complexity, max_complexity}` summed over descendants (max_complexity is the maximum; all 0 when there are no metrics). Children are sorted folders first, then by name case-insensitively. Paths are repo-relative with `/` (through `display_path`). Only indexed Python files appear; skipped files from the manifest are not listed.
- `node_id` is the graph's own node id, which still contains the absolute server path (the known H1 limitation); the frontend needs it to find the node on the graph. `path` and `name` never contain the server path (tested).
- Frontend: a "Files" button in the graph top bar opens a collapsible tree (loaded lazily through `useTree` the first time it opens). A file row shows a complexity badge (the file's max complexity; amber from 10, red from 20) and calls `openFile`, which selects the module, flies the camera to it, un-hides the module kind if filtered and switches the Inspector to the Code tab. A folder row has a chevron (expand/collapse) and a name button that highlights every file of the folder that exists in the graph (`highlight`, banner "Files in dir/"). Files whose node is not in the graph are disabled. The Inspector tab moved from local state to `useGraphUi.inspectorTab` (reset to Relationships by select, focus and highlight, set to Code by `openFile`), so behaviour for existing selections is unchanged.
- Sigma: no reducers or `when:` styles were added; the tree drives the canvas only through `openFile` and `highlight`.
- API contract: one new GET endpoint; no existing endpoint, status code or field changed. Zod fields are optional.
- Not done, needs your decision: (1) `tree.json` was written by hand to the documented shape, not captured from the backend (capturing needs a repository re-indexed with schema 3, which needs your approval); `schemas.test.ts` says so. (2) Component tests use `renderToStaticMarkup`, so clicks, the open/close of the panel, camera movement and the Code tab switch in a real browser were not exercised, and nothing was checked in a browser. (3) Expanded folders reset when the panel is remounted (a repo switch); the panel does not auto-expand to the selected file. (4) The panel is a dropdown over the graph at every width rather than a separate side panel; the roadmap sketch said left panel on lg, which can be revisited. (5) CLAUDE.md got a short note about the endpoint and the Files panel.

Status: Verified (automated checks only; manual browser check pending a re-indexed repository).

Milestone H4 - Atlas Clusters and Files View

Status: Verified (2026-10-28). Frontend only; no backend change, no schema bump, no re-index.

Scope: Pass tier F2b (file linkages) and F2c (architectural clusters), plus F4e (filter by path/cluster). Frontend only.

Problem

The atlas is one undifferentiated graph of functions, classes and modules coloured by kind only. There is no grouping by package and no aggregated file-level view, so architecture is hard to read.

Audit findings (read-only, 2026-10-28)

- Every node already has a repo-relative path: NodeAttrs.file is set in buildGraph (frontend/src/graph/model.ts) from /graph `data.file` or parsed from the node id; externals have file ''. The package of a node is the folder part of file.
- Colour is a node attribute (NodeAttrs.color, from KIND_COLOR in palette.ts), so colour-by-package fits the "attribute bindings only, no reducers" rule.
- /graph edges carry only the top-priority `type`, not `kinds` (resolver.py keeps `kinds`; main.py sends `type`). Decision: not adding `kinds`; the files view aggregates all edge types.
- SigmaGraph mounts one graph, runs ForceAtlas2 in a worker and uses sigmaState.ts for state sync; a second (files) graph needs a mode switch.

Implementation

- Package grouping (graph/clusters.ts, new): derive a cluster key per node from the folder of file at a configurable depth (default top two path segments); root files "(root)"; externals "external"; the long tail beyond N clusters grouped into "other". Deterministic colour per cluster from a categorical palette in palette.ts.
- Colour-by-package mode: a toggle (legend/toolbar) that writes node `color` attributes (and restores KIND_COLOR when off) without rebuilding the graph or relaying out; a legend of clusters with counts; clicking a legend entry highlights that cluster's nodes through useGraphUi.highlight.
- Files view (graph/filesView.ts, new): builds a second graphology graph from the built graph, one node per module (merged by file), edge weights = number of underlying cross-file edges of any type, size from degree or total complexity, colour by package. Intra-file edges ignored; externals folded into one node per external module or hidden by a filter. SigmaGraph switches between the full and files graph (mount/swap decided at implementation; declarative styles only, no nodeReducer/edgeReducer/when: functions).
- Code viewer in clusters: selecting a module node in either view opens the existing Inspector Code tab (/source, /node by module entity id). Folder clusters have no code of their own; clicking a cluster highlights its files so one can be picked. Call-chain trace stays on the full graph (disabled or mapped back to the full graph in files view; decide at implementation after checking Inspector props, which were not read in the audit).
- Filter by path/cluster (F4e): a text filter and cluster toggles feeding setNodesState.

Affected files (to verify before implementation): frontend/src/graph/{model,palette,sigmaState,built,layout}.ts, new graph/clusters.ts and graph/filesView.ts with tests, components/graph/{SigmaGraph,Inspector,GraphOverlays}.tsx, the legend component, src/store/useGraphUi.ts and a store for view mode. No backend files.

Acceptance criteria

- Colour by package: toggling on recolours nodes by folder with a legend; toggling off restores kind colours; no relayout and no graph rebuild.
- Root files, externals and the long tail get stable groups; colours are deterministic across reloads.
- Files view shows one node per module with weighted edges equal to the count of aggregated cross-file edges (tested on a fixture); intra-file edges are excluded.
- Selecting a module in either view opens the Code tab for that file; clicking a cluster highlights its files.
- Sigma styles stay declarative (no reducers); performance on a large graph (30k nodes) is not worse than today's ~120 fps pan/zoom target; desktop and below lg both work.
- No backend change, no schema bump, existing frontend tests keep passing.

Tests

- clusters.test.ts: key derivation (depth, root, external, other, Windows paths), colour determinism.
- filesView.test.ts: aggregation weights, intra-file exclusion, external handling, merged module aliases.
- Component or store tests for the toggle and highlight where feasible (renderToStaticMarkup limits apply).
- Commands: `cd frontend && npm test && npm run lint && npm run build`. No live tests unless requested.

API contract impact

None.

Data impact

None. No re-index needed. The optional edge `kinds` field was explicitly declined (2026-10-28).

Evidence (2026-10-28, verified)

Implementation

- frontend/src/graph/clusters.ts (new): clusterKey (folder of the repo-relative file, first `depth` segments, `(root)`, `external`), computeClusters (ranked by size then name, top 12 coloured from CLUSTER_PALETTE, long tail folded into `other`, externals separate), getClusters (cached per graph and depth), applyNodeColors (one updateEachNodeAttributes batch with a `color` hint; no relayout, no rebuild), pathMatcher.
- frontend/src/graph/filesView.ts (new): buildFilesGraph keeps one node per module (module ids reused, so /source, /node, the file tree and search keep working) plus externals; every full-graph edge whose endpoints map to different files adds 1 to that file pair's `weight`; intra-file edges are dropped; the pair's kind is its strongest underlying kind. Files are seeded at the centroid of their symbols and sized by symbol count. describeFileNeighbors gives "Depends on" / "Used by" ordered by weight. getFilesGraph caches per full graph.
- graph/model.ts: EdgeAttrs gains optional `weight`. graph/sigmaState.ts: applyFilters takes an optional per-node predicate (cluster and path filters); still declarative styles only.
- store/useGraphUi.ts: viewMode (symbols | files), colorMode (kind | package), clusterDepth (default 2), hiddenClusters, pathFilter. Entering the files view switches to package colours, maps the selection to its file and drops symbol highlights. focus/highlight with function, class or unknown kinds return to the symbols view (answers, traces and search always land on a graph that has the node); module focus, openFile and folder highlights stay in the files view. Switching back to kind colours clears package filters, whose controls it hides.
- components/graph/SigmaGraph.tsx: one sigma per view. The symbols canvas stays mounted while hidden; the modules canvas mounts on first use and also stays. A hidden view queues colour, filter and focus work and applies it when shown, and its layout is stopped. Filters never hide the selected or highlighted nodes. When a layout ends the camera flies to the selection or frames the highlight instead of resetting. The UI reset moved into a first sibling (ResetUi) so it runs before the canvases mount.
- components/graph/GraphOverlays.tsx: ViewControls (Symbols | Modules, Kind | Package; the view toggle is labelled Modules because the H3 tree button is already "Files"), PackageLegend (depth 1-3, debounced path filter, per-package hide toggle, click a package to highlight its nodes). The legend is bounded below the toolbar and scrolls internally.
- components/graph/Inspector.tsx: files view lists Depends on / Used by and hides call-chain tracing (it stays on the symbols graph).

Automated checks

- `npm test`: 15 files, 190 passed, 28 skipped (live). New: src/graph/clusters.test.ts (key derivation incl. depth, root, external, Windows separators; ranking; `other` fold; determinism across rebuilds of the captured fixture; cache; recolour and restore without moving nodes; path matcher), src/graph/filesView.test.ts (one node per module, aggregated weights, intra-file exclusion, strongest kind, centroid seeding, neighbours by weight, and on the captured fixture: the sum of weights equals the number of cross-file edges), useGraphUi.test.ts (view switching, symbol-only focus returns, cluster and path state).
- `npm run lint`: clean. `npm run build`: tsc and vite build succeed.

Browser checks (headless Chrome over CDP, real GPU, dev server on :5174, backend on :8000)

- pallets/flask scenario, 13/13: package legend lists clusters; clicking one highlights it (banner "Highlighting 1099 symbols: package tests"); toggling hides it; depth 1 regroups; the Modules view swaps legend counts (Module 83, Function 0); searching app.py keeps the Modules view and the inspector shows Depends on (33) / Used by (36) with no trace controls; the Code tab works from the Modules view; searching url_for returns to Symbols; switching back to Modules maps url_for to helpers.py; no console errors.
- django/django (47,122 nodes, 116,479 edges): pan/zoom 145 fps with kind colours, 144 fps with package colours, 107 fps path-filtered, 145 fps in the Modules view (2,933 modules). Package recolour 180 ms. Modules first open 539 ms, again 51 ms; back to Symbols ~200 ms (it was 16.8 s before the canvases were kept mounted). Path filter applies once after typing (~400 ms).
- 390 px phone width: no horizontal scroll; the legend sits under the wrapped toolbar (a first build let it slide under the toolbar; fixed).

Known limits

- Clusters are folders, not communities (Louvain declined). The files view has no per-kind breakdown per edge (edge `kinds` on /graph was declined); the colour shows the strongest kind and the weight counts all kinds.
- Graphs indexed before schema 3 show no metrics in the Code tab (unchanged from H2).
