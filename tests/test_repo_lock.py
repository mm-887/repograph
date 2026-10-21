import harness  # noqa: F401  (must be first: neutralizes import-time side effects)
import threading
import unittest

from app.github.repo_lock import RepoBusy, repo_operation
from app.github.repo_ref import RepoRef


class RepoLockTests(unittest.TestCase):
    def test_second_acquire_of_same_repo_is_busy(self):
        with repo_operation(RepoRef("o", "r")):
            with self.assertRaises(RepoBusy):
                with repo_operation(RepoRef("o", "r")):
                    self.fail("must not enter")

    def test_case_variant_conflicts(self):
        with repo_operation(RepoRef("Foo", "Bar")):
            with self.assertRaises(RepoBusy):
                with repo_operation(RepoRef("foo", "bar")):
                    self.fail("must not enter")

    def test_different_repos_are_independent(self):
        with repo_operation(RepoRef("o", "a")):
            with repo_operation(RepoRef("o", "b")):
                pass

    def test_released_after_success(self):
        with repo_operation(RepoRef("o", "r")):
            pass
        with repo_operation(RepoRef("o", "r")):
            pass

    def test_released_after_exception(self):
        with self.assertRaises(RuntimeError):
            with repo_operation(RepoRef("o", "r")):
                raise RuntimeError("boom")
        with repo_operation(RepoRef("o", "r")):
            pass

    def test_only_one_thread_enters(self):
        n = 8
        barrier = threading.Barrier(n)
        hold = threading.Event()
        lock = threading.Lock()
        state = {"inside": 0, "max": 0, "entered": 0, "busy": 0}

        def worker():
            barrier.wait()
            try:
                with repo_operation(RepoRef("o", "r")):
                    with lock:
                        state["inside"] += 1
                        state["entered"] += 1
                        state["max"] = max(state["max"], state["inside"])
                    hold.wait(timeout=2)
                    with lock:
                        state["inside"] -= 1
            except RepoBusy:
                with lock:
                    state["busy"] += 1
                    if state["busy"] == n - 1:
                        hold.set()

        threads = [threading.Thread(target=worker) for _ in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
        self.assertEqual(state["entered"], 1)
        self.assertEqual(state["max"], 1)
        self.assertEqual(state["busy"], n - 1)


if __name__ == "__main__":
    unittest.main()
