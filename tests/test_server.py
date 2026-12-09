"""HTTP integration tests against the actual loopback app and built frontend."""

import json
import re
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection

from contact_manager.server import FRONTEND, LocalServer


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = cls.enterClassContext(LocalServer(0, FRONTEND))
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        connection = HTTPConnection(*cls.server.server_address, timeout=5)
        with closing(connection):
            connection.request("GET", "/")
            response = connection.getresponse()
            page = response.read()
            match = re.search(rb'name="contact-manager-session" content="([0-9a-f]{64})"', page)
            if response.status != 200 or match is None:
                raise AssertionError("The application did not deliver a valid bootstrap document.")
            cls.session = match[1].decode()

    def request(self, path, headers=None, method="GET"):
        with closing(HTTPConnection(*self.server.server_address, timeout=5)) as connection:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.headers, response.read()

    def test_bind_and_bootstrap(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, headers, body = self.request("/", {"Sec-Fetch-Site": "none"})
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Contact Manager</title>", body)
        self.assertIn(self.session.encode(), body)
        self.assertNotIn(b"__CONTACT_MANAGER_SESSION__", body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertIsNone(headers["Access-Control-Allow-Origin"])

    def test_built_assets_are_served_without_session_token(self):
        for path, mime in (("/assets/main.js", "text/javascript"), ("/assets/main.css", "text/css")):
            with self.subTest(path=path):
                status, headers, body = self.request(path, {"Sec-Fetch-Site": "same-origin"})
                self.assertEqual(status, 200)
                self.assertEqual(headers.get_content_type(), mime)
                self.assertGreater(len(body), 100)
                self.assertNotIn(self.session.encode(), body)

    def test_status_requires_correct_session(self):
        for headers in ({}, {"X-Contact-Session": "stale"}, {"X-Contact-Session": "é"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/api/status", headers)[0], 403)
        status, _, body = self.request("/api/status", {
            "X-Contact-Session": self.session,
            "Origin": self.server.origin,
            "Sec-Fetch-Site": "same-origin",
        })
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ready"})

    def test_rejects_cross_origin_and_host_even_with_valid_session(self):
        for extra in (
            {"Host": "example.invalid"},
            {"Origin": "http://example.invalid"},
            {"Origin": "null"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "same-site"},
        ):
            with self.subTest(headers=extra):
                self.assertEqual(self.request("/", extra)[0], 403)
                self.assertEqual(self.request("/api/status", {"X-Contact-Session": self.session, **extra})[0], 403)

    def test_rejects_missing_and_duplicated_host(self):
        with closing(HTTPConnection(*self.server.server_address, timeout=5)) as connection:
            for values in ([], [self.server.host, self.server.host]):
                with self.subTest(values=values):
                    connection.putrequest("GET", "/", skip_host=True)
                    for value in values:
                        connection.putheader("Host", value)
                    connection.endheaders()
                    response = connection.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()

    def test_secrets_rotate_on_new_server(self):
        with LocalServer(0, FRONTEND) as another:
            self.assertNotEqual(another.session, self.session)

    def test_preflight_and_write_requests_have_no_handler(self):
        for method in ("POST", "PUT", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                status, headers, _ = self.request("/api/status", {"X-Contact-Session": self.session}, method)
                self.assertEqual(status, 501)
                self.assertIsNone(headers["Access-Control-Allow-Origin"])

    def test_only_explicit_paths_are_served(self):
        for path in ("/assets/../index.html", "/assets/%2e%2e/index.html", "/index.html", "/api/import"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 404)
