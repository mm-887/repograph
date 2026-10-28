import harness
import os
from unittest import mock

from fastapi.testclient import TestClient

from app import config, main


class SourceApiTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.root = self.make_checkout("o", "r", {
            "pkg/mod.py": "def f():\n    return 1\n",
            "README.md": "# title\n",
            "notes.txt": "one\ntwo",
            "empty.py": "",
        })
        with open(os.path.join(self.root, ".git", "config"), "w") as f:
            f.write("[remote]\n\turl = https://token@example.com/x\n")
        with open(os.path.join(self.tmp, "secret.txt"), "w") as f:
            f.write("outside")

    def get(self, path, owner="o", repo="r"):
        return self.client.get(f"/repos/{owner}/{repo}/source", params={"path": path})

    def raw(self, query, owner="o", repo="r"):
        return self.client.get(f"/repos/{owner}/{repo}/source?{query}")

    def test_valid_read_returns_exact_content(self):
        r = self.get("pkg/mod.py")
        self.assertEqual(r.status_code, 200)
        with open(os.path.join(self.root, "pkg", "mod.py"), "rb") as f:
            on_disk = f.read().decode()
        self.assertEqual(r.json(), {"path": "pkg/mod.py", "language": "python", "content": on_disk, "lines": 2, "truncated": False})

    def test_languages_and_line_counts(self):
        self.assertEqual(self.get("README.md").json()["language"], "markdown")
        notes = self.get("notes.txt").json()
        self.assertEqual((notes["language"], notes["lines"]), ("text", 2))
        empty = self.get("empty.py").json()
        self.assertEqual((empty["content"], empty["lines"], empty["truncated"]), ("", 0, False))

    def test_oversized_file_is_cut_at_a_line_boundary_and_flagged(self):
        with open(os.path.join(self.root, "big.py"), "w", newline="\n") as f:
            f.write("".join(f"line {i}\n" for i in range(50)))
        with mock.patch.object(config, "SOURCE_MAX_BYTES", 40):
            body = self.get("big.py").json()
        self.assertTrue(body["truncated"])
        self.assertLessEqual(len(body["content"].encode()), 40)
        self.assertTrue(body["content"].endswith("\n"))
        self.assertLess(body["lines"], 50)

    def test_file_exactly_at_the_cap_is_not_truncated(self):
        with open(os.path.join(self.root, "exact.txt"), "w", newline="\n") as f:
            f.write("x" * 40)
        with mock.patch.object(config, "SOURCE_MAX_BYTES", 40):
            body = self.get("exact.txt").json()
        self.assertFalse(body["truncated"])
        self.assertEqual(len(body["content"]), 40)

    def test_invalid_utf8_is_replaced_not_fatal(self):
        with open(os.path.join(self.root, "latin.py"), "wb") as f:
            f.write(b"x = '\xe9'\n")
        r = self.get("latin.py")
        self.assertEqual(r.status_code, 200)
        self.assertIn("\ufffd", r.json()["content"])

    def test_binary_file_is_refused(self):
        with open(os.path.join(self.root, "blob.bin"), "wb") as f:
            f.write(b"\x00\x01\x02binary")
        r = self.get("blob.bin")
        self.assertEqual(r.status_code, 415)
        self.assertIsInstance(r.json()["detail"], str)

    def test_unsafe_paths_are_rejected_with_400(self):
        cases = [
            "../secret.txt",
            "pkg/../../secret.txt",
            "pkg/../pkg/mod.py",
            "./pkg/mod.py",
            "pkg//mod.py",
            "pkg/",
            "/etc/passwd",
            "C:/Windows/win.ini",
            "C:secret.txt",
            "pkg\\mod.py",
            "..\\secret.txt",
            "pkg/mod.py\0",
            "   ",
            "",
        ]
        for path in cases:
            with self.subTest(path=path):
                r = self.get(path)
                self.assertEqual(r.status_code, 400)
                self.assertIsInstance(r.json()["detail"], str)

    def test_encoded_separators_and_dots_are_decoded_then_rejected(self):
        for query in ("path=%2e%2e%2fsecret.txt", "path=..%2Fsecret.txt", "path=%2e%2e/secret.txt", "path=..%5Csecret.txt", "path=pkg%5Cmod.py", "path=%2Fetc%2Fpasswd"):
            with self.subTest(query=query):
                self.assertEqual(self.raw(query).status_code, 400)

    def test_literal_percent_sequences_are_just_a_missing_file(self):
        r = self.get("%2e%2e/secret.txt")
        self.assertEqual(r.status_code, 404)

    def test_git_metadata_is_never_served(self):
        for path in (".git/config", ".git/HEAD", ".GIT/config", ".git./config", ".git /config", "pkg/.git/x"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 400)

    def test_missing_file_directory_and_repo(self):
        self.assertEqual(self.get("nope.py").status_code, 404)
        self.assertEqual(self.get("pkg").status_code, 404)
        self.assertEqual(self.get("pkg/mod.py", repo="missing").status_code, 404)

    def test_invalid_repo_ids_are_400(self):
        self.assertEqual(self.get("pkg/mod.py", owner="bad owner").status_code, 400)
        self.assertEqual(self.get("pkg/mod.py", repo="con").status_code, 400)

    def test_path_over_the_text_limit_is_400(self):
        with mock.patch.object(config, "MAX_QUESTION_CHARS", 10):
            self.assertEqual(self.get("a/" * 20).status_code, 400)

    def test_missing_path_parameter_is_422(self):
        self.assertEqual(self.client.get("/repos/o/r/source").status_code, 422)

    def test_symlink_escaping_the_checkout_is_refused(self):
        link = os.path.join(self.root, "link.txt")
        try:
            os.symlink(os.path.join(self.tmp, "secret.txt"), link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        r = self.get("link.txt")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("outside", r.text)

    def test_symlinked_directory_escape_is_refused(self):
        outside = os.path.join(self.tmp, "outdir")
        os.makedirs(outside)
        with open(os.path.join(outside, "x.txt"), "w") as f:
            f.write("outside")
        try:
            os.symlink(outside, os.path.join(self.root, "linkdir"), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        r = self.get("linkdir/x.txt")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("outside", r.text)

    def test_symlink_into_git_metadata_is_refused(self):
        try:
            os.symlink(os.path.join(self.root, ".git", "config"), os.path.join(self.root, "cfg.txt"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        r = self.get("cfg.txt")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("token", r.text)

    def test_source_does_not_touch_git_or_the_index(self):
        before = harness.FAKE_VECTOR_STORE.index_calls
        self.get("pkg/mod.py")
        self.assertEqual(harness.FAKE_VECTOR_STORE.index_calls, before)
        self.assertFalse(os.listdir(self.graphs_dir))


if __name__ == "__main__":
    import unittest
    unittest.main()
