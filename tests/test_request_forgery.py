import harness
from unittest import mock

from fastapi.testclient import TestClient

from app import config, main

GOOD_ORIGIN = "http://localhost:5173"
EVIL_ORIGIN = "https://evil.example"


class RequestForgeryTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.write_repo("o", "r", harness.SAMPLE_FILES)

    def _post_index(self, **headers):
        return self.client.post("/repos/o/r/index?refresh=false", headers=headers)

    def test_foreign_origin_post_is_403_and_has_no_side_effect(self):
        with mock.patch.object(main, "index_repo") as index:
            r = self._post_index(Origin=EVIL_ORIGIN)
        self.assertEqual(r.status_code, 403)
        self.assertIsInstance(r.json()["detail"], str)
        index.assert_not_called()

    def test_foreign_origin_on_clone_and_ask(self):
        with mock.patch.object(main, "clone_repo") as clone:
            r = self.client.post("/repos/clone", json={"repo_url": "o/r"}, headers={"Origin": EVIL_ORIGIN})
        self.assertEqual(r.status_code, 403)
        clone.assert_not_called()
        r = self.client.post("/repos/o/r/ask", json={"question": "hi"}, headers={"Origin": EVIL_ORIGIN})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(harness.FAKE_VECTOR_STORE.search_calls, [])

    def test_null_origin_is_rejected(self):
        self.assertEqual(self._post_index(Origin="null").status_code, 403)

    def test_allowed_origin_and_missing_origin_work(self):
        self.assertEqual(self._post_index(Origin=GOOD_ORIGIN).status_code, 200)
        self.assertEqual(self._post_index().status_code, 200)

    def test_get_with_foreign_origin_is_not_blocked(self):
        self.assertEqual(self.client.get("/", headers={"Origin": EVIL_ORIGIN}).status_code, 200)

    def test_bad_host_is_400(self):
        r = self.client.get("/", headers={"Host": "evil.example:8000"})
        self.assertEqual(r.status_code, 400)
        self.assertIsInstance(r.json()["detail"], str)

    def test_loopback_hosts_with_ports_are_accepted(self):
        for host in ("127.0.0.1:8000", "localhost:8000", "localhost", "[::1]:8000"):
            self.assertEqual(self.client.get("/", headers={"Host": host}).status_code, 200, host)

    def test_host_lookalike_is_rejected(self):
        for host in ("localhost.evil.example", "127.0.0.1.evil.example:8000", ""):
            self.assertEqual(self.client.get("/", headers={"Host": host}).status_code, 400, host)

    def test_allowed_lists_are_read_per_request(self):
        with mock.patch.object(config, "ALLOWED_ORIGINS", [EVIL_ORIGIN]):
            self.assertEqual(self._post_index(Origin=EVIL_ORIGIN).status_code, 200)
            self.assertEqual(self._post_index(Origin=GOOD_ORIGIN).status_code, 403)

    def test_defaults_cover_the_dev_ports(self):
        for port in (5173, 5174, 5175):
            self.assertIn(f"http://localhost:{port}", config.ALLOWED_ORIGINS)
            self.assertIn(f"http://127.0.0.1:{port}", config.ALLOWED_ORIGINS)


if __name__ == "__main__":
    import unittest
    unittest.main()
