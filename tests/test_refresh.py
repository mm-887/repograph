import harness
import os
import threading
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from git.exc import GitCommandError

from app import config, main
from app.github import sync
from app.github.repo_ref import RepoRef
from app.graph import manifest

OLD = "a" * 40
NEW = "b" * 40


class FakeGit:
    def __init__(self, state):
        self.state = state

    def fetch(self, *args, **kwargs):
        self.state.fetch_calls.append((args, kwargs))
        if self.state.fetch_gate:
            self.state.fetch_gate()
        if self.state.fetch_error:
            raise GitCommandError("fetch", 128, stderr="fatal: C:\\secret\\path token=abc")
        self.state.fetched = self.state.remote

    def rev_parse(self, name):
        assert name == "FETCH_HEAD"
        return self.state.fetched + "\n"

    def reset(self, *args):
        self.state.resets.append(args)
        if args[1] in self.state.reset_fail:
            raise GitCommandError("reset", 128, stderr="fatal: C:\\secret\\path")
        self.state.head = args[1]


class RepoState:
    def __init__(self):
        self.head = OLD
        self.remote = NEW
        self.fetched = None
        self.origin = "https://github.com/o/r.git"
        self.dirty = False
        self.fetch_error = False
        self.fetch_gate = None
        self.reset_fail = set()
        self.fetch_calls = []
        self.resets = []
        self.constructed = 0


class RefreshTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.state = RepoState()
        state = self.state

        class FakeRepo:
            def __init__(self, path):
                state.constructed += 1
                self.git = FakeGit(state)
                self.head = SimpleNamespace(commit=SimpleNamespace(hexsha=state.head))
                self.remotes = SimpleNamespace(origin=SimpleNamespace(url=state.origin))

            def is_dirty(self, untracked_files=True):
                assert untracked_files is False, "untracked files must not block a refresh"
                return state.dirty

        patcher = mock.patch.object(sync, "Repo", FakeRepo)
        patcher.start()
        self.addCleanup(patcher.stop)
        sha_patch = mock.patch.object(manifest, "get_commit_sha", side_effect=lambda path: state.head)
        sha_patch.start()
        self.addCleanup(sha_patch.stop)

        self.root = self.make_checkout("o", "r", harness.SAMPLE_FILES)
        self.client = TestClient(main.app)
        self.quiet_client = TestClient(main.app, raise_server_exceptions=False)

    def refresh(self, client=None):
        return (client or self.client).post("/repos/o/r/index", params={"refresh": "true"})

    def pickle_path(self):
        return os.path.join(self.graphs_dir, "o_r.pickle")

    def snapshot(self):
        return {p: os.stat(p).st_mtime_ns for p in (self.pickle_path(), manifest.manifest_path("o", "r"))}

    # --- success paths -------------------------------------------------------------------------------------

    def test_refresh_moves_checkout_then_indexes_and_records_shas(self):
        r = self.refresh()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["refresh"], {"previous": OLD, "current": NEW, "changed": True})
        self.assertEqual(body["commit_sha"], NEW)
        self.assertGreater(body["graph"]["nodes"], 0)
        self.assertEqual(self.state.fetch_calls, [(("origin", "HEAD"), {})])
        self.assertEqual(self.state.resets, [("--hard", NEW)])
        m = manifest.read_manifest("o", "r")
        self.assertEqual((m["state"], m["commit_sha"], m["refreshed_from"]), ("complete", NEW, OLD))
        self.assertEqual(len(harness.FAKE_VECTOR_STORE.index_calls), 1)

    def test_no_change_skips_reset_but_still_reindexes(self):
        self.state.remote = OLD
        r = self.refresh()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["refresh"], {"previous": OLD, "current": OLD, "changed": False})
        self.assertEqual(self.state.resets, [])
        self.assertIsNone(manifest.read_manifest("o", "r")["refreshed_from"])
        self.assertEqual(len(harness.FAKE_VECTOR_STORE.index_calls), 1)

    def test_shallow_checkout_is_fetched_shallow(self):
        with open(os.path.join(self.root, ".git", "shallow"), "w") as f:
            f.write(OLD + "\n")
        self.assertEqual(self.refresh().status_code, 200)
        self.assertEqual(self.state.fetch_calls, [(("origin", "HEAD"), {"depth": 1})])

    def test_origin_spelling_variants_are_accepted(self):
        for origin in ("https://github.com/o/r", "https://github.com/o/r.git", "https://github.com/O/R/"):
            self.state.origin = origin
            self.state.head = OLD
            self.assertEqual(self.refresh().status_code, 200, origin)

    # --- refusals and failures leave everything as it was --------------------------------------------------------

    def test_dirty_tree_is_409_and_nothing_runs(self):
        self.state.dirty = True
        r = self.refresh()
        self.assertEqual(r.status_code, 409)
        self.assertIn("local changes", r.json()["detail"])
        self.assertEqual((self.state.fetch_calls, self.state.resets), ([], []))
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, [])

    def test_wrong_origin_is_409_and_nothing_runs(self):
        for origin in ("https://github.com/evil/r.git", "https://example.com/o/r.git", "git@github.com:o/r.git", ""):
            self.state.origin = origin
            r = self.refresh()
            self.assertEqual(r.status_code, 409, origin)
            self.assertIn("origin", r.json()["detail"])
        self.assertEqual((self.state.fetch_calls, self.state.resets), ([], []))
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, [])

    def test_fetch_failure_is_500_sanitized_and_keeps_the_previous_index(self):
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        before = self.snapshot()
        harness.FAKE_VECTOR_STORE.reset()
        self.state.fetch_error = True

        r = self.refresh()
        self.assertEqual(r.status_code, 500)
        detail = r.json()["detail"]
        self.assertIsInstance(detail, str)
        self.assertNotIn("secret", detail)
        self.assertNotIn("token", detail)
        self.assertEqual(self.state.resets, [])
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, [])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.state.head, OLD)

    def test_reset_failure_is_500_and_does_not_index(self):
        self.state.reset_fail = {NEW}
        r = self.refresh()
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("secret", r.json()["detail"])
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, [])

    def test_unreadable_checkout_is_500(self):
        with mock.patch.object(sync, "Repo", side_effect=RuntimeError("C:\\leak")):
            r = self.refresh()
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("leak", r.json()["detail"])

    # --- rollback ------------------------------------------------------------------------------------------------

    def test_index_failure_after_reset_rolls_the_checkout_back(self):
        with mock.patch.object(main, "index_repo", side_effect=RuntimeError("boom")):
            r = self.refresh(self.quiet_client)
        self.assertEqual(r.status_code, 500)
        self.assertEqual(self.state.resets, [("--hard", NEW), ("--hard", OLD)])
        self.assertEqual(self.state.head, OLD)

    def test_index_limit_after_reset_is_413_and_rolls_back(self):
        self.assertEqual(self.client.post("/repos/o/r/index?refresh=false").status_code, 200)
        before = self.snapshot()
        self.state.head = OLD
        self.state.resets.clear()
        with mock.patch.object(config, "INDEX_MAX_FILES", 0):
            r = self.refresh()
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.state.resets, [("--hard", NEW), ("--hard", OLD)])
        self.assertEqual(self.snapshot(), before)

    def test_no_rollback_when_nothing_moved(self):
        self.state.remote = OLD
        with mock.patch.object(main, "index_repo", side_effect=RuntimeError("boom")):
            self.assertEqual(self.refresh(self.quiet_client).status_code, 500)
        self.assertEqual(self.state.resets, [])

    def test_failed_rollback_does_not_mask_the_index_error(self):
        self.state.reset_fail = {OLD}
        with mock.patch.object(main, "index_repo", side_effect=RuntimeError("boom")):
            r = self.refresh(self.quiet_client)
        self.assertEqual(r.status_code, 500)
        self.assertEqual(self.state.resets, [("--hard", NEW), ("--hard", OLD)])

    def test_rollback_helper_never_raises(self):
        ref = RepoRef("o", "r")
        self.state.reset_fail = {OLD}
        self.assertFalse(sync.rollback_checkout(ref, OLD))
        self.assertTrue(sync.rollback_checkout(ref, NEW))

    # --- defaults ------------------------------------------------------------------------------------------------

    def test_plain_index_refreshes_by_default(self):
        plain = self.client.post("/repos/o/r/index")
        self.assertEqual(plain.status_code, 200)
        self.assertEqual(plain.json()["refresh"], {"previous": OLD, "current": NEW, "changed": True})
        self.assertEqual(self.state.resets, [("--hard", NEW)])

    def test_explicit_refresh_false_and_clone_reuse_never_touch_git(self):
        with mock.patch.object(sync, "Repo", side_effect=AssertionError("git must not be used without refresh")):
            explicit_false = self.client.post("/repos/o/r/index", params={"refresh": "false"})
            reuse = self.client.post("/repos/clone", json={"repo_url": "https://github.com/o/r"})
        for r in (explicit_false, reuse):
            self.assertEqual(r.status_code, 200)
        self.assertNotIn("refresh", explicit_false.json())
        self.assertIn("commit_sha", explicit_false.json())
        self.assertEqual(self.state.constructed, 0)

    def test_plain_index_is_refused_for_a_foreign_origin(self):
        self.state.origin = "https://github.com/evil/other.git"
        r = self.client.post("/repos/o/r/index")
        self.assertEqual(r.status_code, 409)
        self.assertIsInstance(r.json()["detail"], str)
        self.assertEqual(self.state.resets, [])

    def test_missing_repo_is_404_even_with_refresh(self):
        r = self.client.post("/repos/o/missing/index", params={"refresh": "true"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.state.constructed, 0)

    def test_invalid_refresh_value_is_a_validation_error(self):
        self.assertEqual(self.client.post("/repos/o/r/index", params={"refresh": "maybe"}).status_code, 422)

    # --- locking -------------------------------------------------------------------------------------------------

    def test_refresh_holds_the_repo_lock(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def gate():
            entered.set()
            self.assertTrue(release.wait(timeout=10))

        self.state.fetch_gate = gate
        results = {}
        t = threading.Thread(target=lambda: results.update(a=self.refresh(TestClient(main.app))))
        t.start()
        try:
            self.assertTrue(entered.wait(timeout=10))
            for second in (self.client.post("/repos/o/r/index"), self.refresh()):
                self.assertEqual(second.status_code, 409)
                self.assertIn("already being", second.json()["detail"])
        finally:
            release.set()
            t.join(timeout=10)
        self.assertEqual(results["a"].status_code, 200)
        self.assertEqual(self.refresh().status_code, 200)  # released afterwards


if __name__ == "__main__":
    import unittest
    unittest.main()
