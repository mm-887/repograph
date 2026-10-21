import harness
import os
import unittest

from app.github.repo_ref import InvalidRepoError, RepoRef, checkout_path, parse_repo_url, validate_repo_id


class ParseRepoUrlTests(unittest.TestCase):
    def test_valid_forms_normalize_to_same_ref(self):
        for url in (
            "https://github.com/psf/requests",
            "https://github.com/psf/requests/",
            "https://github.com/psf/requests.git",
            "https://github.com/psf/requests.git/",
            "  https://github.com/psf/requests  ",
            "psf/requests",
            "psf/requests.git",
        ):
            with self.subTest(url=url):
                ref = parse_repo_url(url)
                self.assertEqual((ref.owner, ref.repo), ("psf", "requests"))
                self.assertEqual(ref.url, "https://github.com/psf/requests")

    def test_case_is_preserved(self):
        ref = parse_repo_url("https://github.com/mm-887/RapidSOS")
        self.assertEqual((ref.owner, ref.repo), ("mm-887", "RapidSOS"))

    def test_existing_data_names_are_valid(self):
        for o, r in (("fastapi", "fastapi"), ("mm-887", "RapidSOS"), ("mm-887", "repograph"), ("pallets", "markupsafe"),
                     ("psf", "requests"), ("pypa", "sampleproject"), ("django", "django"), ("o", "-x"), ("o", "_x")):
            with self.subTest(o=o, r=r):
                validate_repo_id(o, r)

    def test_invalid_inputs_rejected_with_string_message(self):
        bad = [
            "", "   ", "nonsense", "https://github.com/psf", "https://github.com/psf/requests/tree/main",
            "https://github.com/a/b/c", "http://github.com/o/r", "file:///etc/passwd", "ftp://github.com/o/r",
            "https://gitlab.com/o/r", "https://www.github.com/o/r", "https://user@github.com/o/r",
            "https://github.com:443/o/r", "git@github.com:o/r.git", "https://github.com/o/r?x=1", "https://github.com/o/r#x",
            "..", ".", "o/..", "../r", "o/.", "%2e%2e/r", "o/%2e%2e", "o%5Cr", "o/%5C", "o\\r", "o/r\\..\\x", "o/ r",
            "o//r", "/o/r", "o/r-", "o/r_", "o/r.", "o/a..b", "1/2.3.4", "o/con", "o/NUL.txt", "o/com1",
            "o_x/r", "-o/r", "o-/r", "a" * 40 + "/r", "o/" + "r" * 101,
        ]
        for url in bad:
            with self.subTest(url=url):
                with self.assertRaises(InvalidRepoError) as cm:
                    parse_repo_url(url)
                self.assertTrue(str(cm.exception))

    def test_non_string_rejected(self):
        with self.assertRaises(InvalidRepoError):
            parse_repo_url(None)


class CheckoutPathTests(harness.IsolatedTestCase):
    def test_path_inside_repos_dir(self):
        p = checkout_path(RepoRef("o", "r"))
        self.assertEqual(p, os.path.realpath(os.path.join(self.repos_dir, "o", "r")))

    def test_symlink_escape_rejected(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.makedirs(os.path.join(self.repos_dir, "o"))
        link = os.path.join(self.repos_dir, "o", "r")
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(InvalidRepoError):
            checkout_path(RepoRef("o", "r"))


if __name__ == "__main__":
    unittest.main()
