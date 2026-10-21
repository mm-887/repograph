import harness
import os
import stat
from unittest import mock

from git.exc import GitCommandError

from app.github import sync
from app.github.repo_ref import InvalidRepoError
from app.github.sync import CloneFailed, RepoAlreadyExists, SuspiciousCheckout, clone_repo


def _populate(to, readonly=True):
    os.makedirs(os.path.join(to, ".git", "objects"))
    with open(os.path.join(to, ".git", "HEAD"), "w") as f:
        f.write("ref: refs/heads/main\n")
    obj = os.path.join(to, ".git", "objects", "pack")
    with open(obj, "w") as f:
        f.write("x")
    if readonly:
        os.chmod(obj, stat.S_IREAD)


class SyncTests(harness.IsolatedTestCase):
    def _tmp_entries(self):
        return os.listdir(self.tmp_dir) if os.path.isdir(self.tmp_dir) else []

    def test_success_publishes_to_final_path_and_leaves_no_temp(self):
        calls = []

        def fake(url, to, **kwargs):
            calls.append((url, kwargs))
            _populate(to)

        with mock.patch("git.Repo.clone_from", side_effect=fake):
            path, owner, repo = clone_repo("https://github.com/o/r")
        self.assertEqual((owner, repo), ("o", "r"))
        self.assertEqual(calls, [("https://github.com/o/r.git", {"depth": 1})])
        self.assertTrue(os.path.isfile(os.path.join(path, ".git", "HEAD")))
        self.assertEqual(os.path.realpath(path), os.path.realpath(os.path.join(self.repos_dir, "o", "r")))
        self.assertEqual(self._tmp_entries(), [])

    def test_clone_failure_cleans_temp_even_with_readonly_files(self):
        def fake(url, to, **kwargs):
            _populate(to, readonly=True)
            raise GitCommandError("clone", 128, stderr="fatal: C:\\secret\\path token=abc")

        with mock.patch("git.Repo.clone_from", side_effect=fake):
            with self.assertRaises(CloneFailed) as cm:
                clone_repo("https://github.com/o/r")
        self.assertNotIn("secret", str(cm.exception))
        self.assertNotIn("token", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.repos_dir, "o", "r")))
        self.assertEqual(self._tmp_entries(), [])

    def test_unexpected_clone_error_is_generic(self):
        with mock.patch("git.Repo.clone_from", side_effect=RuntimeError("C:\\leak")):
            with self.assertRaises(CloneFailed) as cm:
                clone_repo("o/r")
        self.assertEqual(str(cm.exception), "Clone failed")
        self.assertEqual(self._tmp_entries(), [])

    def test_publish_failure_leaves_no_official_checkout(self):
        with mock.patch("git.Repo.clone_from", side_effect=lambda url, to, **kw: _populate(to)), \
                mock.patch.object(sync.os, "rename", side_effect=PermissionError("denied")):
            with self.assertRaises(CloneFailed):
                clone_repo("o/r")
        self.assertFalse(os.path.exists(os.path.join(self.repos_dir, "o", "r")))
        self.assertEqual(self._tmp_entries(), [])

    def test_existing_valid_checkout_raises_and_does_not_clone(self):
        self.make_checkout("o", "r", {"a.py": "x = 1\n"})
        with self.assertRaises(RepoAlreadyExists) as cm:
            clone_repo("https://github.com/o/r.git")
        self.assertEqual((cm.exception.ref.owner, cm.exception.ref.repo), ("o", "r"))

    def test_existing_non_checkout_is_reported_and_kept(self):
        folder = os.path.join(self.repos_dir, "o", "r")
        os.makedirs(folder)
        with open(os.path.join(folder, "keep.txt"), "w") as f:
            f.write("data")
        with self.assertRaises(SuspiciousCheckout):
            clone_repo("o/r")
        self.assertTrue(os.path.isfile(os.path.join(folder, "keep.txt")))

    def test_url_variants_resolve_to_same_path(self):
        self.make_checkout("o", "r", {})
        paths = set()
        for url in ("https://github.com/o/r", "https://github.com/o/r.git", "https://github.com/o/r/", "o/r"):
            with self.assertRaises(RepoAlreadyExists) as cm:
                clone_repo(url)
            paths.add(cm.exception.path)
        self.assertEqual(len(paths), 1)

    def test_invalid_url_raises_before_touching_disk(self):
        with self.assertRaises(InvalidRepoError):
            clone_repo("https://github.com/o")
        self.assertFalse(os.path.exists(self.tmp_dir))
