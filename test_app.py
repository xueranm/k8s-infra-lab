"""Exercise real HTTP parsing without binding a port or using the internet."""
import io
import json
import os
import unittest
from unittest.mock import patch

import app


class Socket:
    def __init__(self, request):
        self.incoming = io.BytesIO(request)
        self.outgoing = io.BytesIO()

    def settimeout(self, timeout):
        self.timeout = timeout

    def makefile(self, *args):
        return self.incoming

    def sendall(self, data):
        self.outgoing.write(data)


def request(path, data=None, length=None):
    method = "POST" if data is not None else "GET"
    headers = f"{method} {path} HTTP/1.0\r\n"
    if data is not None:
        headers += f"Content-Length: {len(data) if length is None else length}\r\n"
    conn = Socket((headers + "\r\n").encode() + (data or b""))
    app.Handler(conn, ("127.0.0.1", 12345), None)
    head, body = conn.outgoing.getvalue().split(b"\r\n\r\n", 1)
    return int(head.split()[1]), body


class ApiTest(unittest.TestCase):
    def setUp(self):
        app.accepted = 0
        app.DRAINING.clear()
        self.addCleanup(app.DRAINING.clear)

    def test_start(self):
        with patch.dict(os.environ, FAIL_READY="0"):
            for path in ["/", "/ready", "/live", "/startup"]:
                self.assertEqual(request(path)[0], 200)
            self.assertFalse(json.loads(request("/")[1])["durable"])

    def test_failed_readiness_does_not_kill(self):
        with patch.dict(os.environ, FAIL_READY="1"):
            self.assertEqual(request("/ready")[0], 503)
            self.assertEqual(request("/live")[0], 200)

    def test_drain(self):
        app.DRAINING.set()
        self.assertEqual(request("/ready")[0], 503)
        self.assertEqual(request("/logs", b'{"message":"event"}')[0], 503)
        self.assertEqual(request("/live")[0], 200)

    def test_accept_count(self):
        status, body = request("/logs", b'{"message":"synthetic"}')
        self.assertEqual(status, 200)
        self.assertNotIn(b"synthetic", body)
        self.assertIn(b"lab_events_total 1\n", request("/metrics")[1])

    def test_malformed(self):
        for data, status in [(b'{', 400), (b'\xff', 400), (b'[]', 422), (b'{}', 422)]:
            self.assertEqual(request("/logs", data)[0], status)
        self.assertEqual(app.accepted, 0)

    def test_bounded_input(self):
        self.assertEqual(request("/logs", b"", app.LIMIT + 1)[0], 413)
        self.assertEqual(request("/logs", b"{}", -1)[0], 400)
        self.assertEqual(request("/logs", b"{}", 4)[0], 400)

    def test_unknown_paths(self):
        self.assertEqual(request("/missing")[0], 404)
        self.assertEqual(request("/other", b"{}")[0], 404)


if __name__ == "__main__":
    unittest.main()
