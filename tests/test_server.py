"""HTTP integration tests against the actual loopback app and built frontend."""

import json
import threading
import unittest
from contextlib import closing
from email.message import Message
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch

from contact_manager import server
from contact_manager.server import FRONTEND, LocalHandler, LocalServer
from contact_manager.workspace import WorkspaceError


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = cls.enterClassContext(LocalServer(0, FRONTEND))
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.session = cls.server.session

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
        self.assertNotIn(self.session.encode(), body)
        self.assertNotIn(self.server.csrf.encode(), body)
        self.assertIn("#access=" + self.session, self.server.launch_url)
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
        self.assertEqual(json.loads(body), {"status": "ready", "vault": False, "csrf": self.server.csrf})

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

    def test_preflight_and_unsupported_methods_have_no_handler(self):
        for method in ("PUT", "DELETE", "OPTIONS"):
            with self.subTest(method=method):
                status, headers, _ = self.request("/api/status", {"X-Contact-Session": self.session}, method)
                self.assertEqual(status, 501)
                self.assertIsNone(headers["Access-Control-Allow-Origin"])

    def test_only_explicit_paths_are_served(self):
        for path in ("/assets/../index.html", "/assets/%2e%2e/index.html", "/index.html"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 404)


class RequestLimitsTests(unittest.TestCase):
    def test_server_does_not_allocate_a_worker_at_capacity(self):
        with patch.object(server, "MAX_CONNECTIONS", 1), LocalServer(0, FRONTEND) as app:
            with patch.object(ThreadingHTTPServer, "process_request") as start, patch.object(app, "shutdown_request") as close:
                first, excess = Mock(), Mock()
                app.process_request(first, None)
                app.process_request(excess, None)
                start.assert_called_once_with(first, None)
                close.assert_called_once_with(excess)
                with patch.object(ThreadingHTTPServer, "process_request_thread"):
                    app.process_request_thread(first, None)
                app.process_request(excess, None)
                self.assertEqual(start.call_count, 2)

    def test_upload_total_deadline_does_not_reset_on_partial_read(self):
        handler = object.__new__(LocalHandler)
        handler.headers = Message()
        handler.headers["Content-Type"] = "application/octet-stream"
        handler.headers["Content-Length"] = "2"
        handler.connection = Mock()
        handler.connection.gettimeout.return_value = 5
        handler.rfile = Mock()
        handler.rfile.read1.side_effect = [b"a", b"b"]
        with patch.object(server, "monotonic", side_effect=(100, 101, 131)):
            with self.assertRaisesRegex(WorkspaceError, "upload timed out") as error:
                handler._body("application/octet-stream", 2)
        self.assertEqual(error.exception.status, 408)
        handler.rfile.read1.assert_called_once_with(2)
        handler.connection.settimeout.assert_called_with(5)

    def test_ambiguous_json_is_rejected_before_dispatch(self):
        bad = (b'{"confirmed":false,"confirmed":true}', b'{"options":{"exclude":false,"exclude":true}}',
               b'{"epoch":NaN}', b'{"epoch":Infinity}')
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaisesRegex(WorkspaceError, "malformed"):
                LocalHandler._object(payload)
        self.assertEqual(LocalHandler._object(b'{"options":{"exclude":false},"epoch":1}'),
                         {"options": {"exclude": False}, "epoch": 1})
