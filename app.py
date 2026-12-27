"""Synthetic log API. Never store the submitted body or log its contents."""
import json
import os
import signal
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DRAINING = threading.Event()
LIMIT = 16_384
LOCK = threading.Lock()
accepted = 0


def classify(body):
    if len(body) > LIMIT:
        return 413
    try:
        event = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return 400
    if not isinstance(event, dict) or not isinstance(event.get("message"), str):
        return 422
    return 200


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(4)
        super().setup()

    def log_message(self, *args):
        pass  # never record arbitrary request paths

    def reply(self, status, payload, content_type="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/live", "/startup"):
            return self.reply(200, {"ok": True})
        if self.path == "/ready":
            ok = not DRAINING.is_set() and os.getenv("FAIL_READY") != "1"
            return self.reply(200 if ok else 503, {"ready": ok})
        if self.path == "/metrics":
            with LOCK:
                value = accepted
            metrics = f"# TYPE lab_events_total counter\nlab_events_total {value}\n"
            return self.reply(200, metrics.encode(), "text/plain; version=0.0.4")
        if self.path == "/":
            return self.reply(200, {"pod": socket.gethostname(), "durable": False})
        self.reply(404, {"error": "unknown path"})

    def do_POST(self):
        global accepted
        if self.path != "/logs":
            return self.reply(404, {"error": "unknown path"})
        if DRAINING.is_set():
            return self.reply(503, {"error": "draining"})
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            return self.reply(400, {"error": "one Content-Length is required"})
        try:
            length = int(self.headers["Content-Length"])
        except ValueError:
            length = -1
        if length < 0 or length > LIMIT:
            return self.reply(413 if length > LIMIT else 400, {"error": "invalid length"})
        data = self.rfile.read(length)
        status = classify(data) if len(data) == length else 400
        if status == 200:
            with LOCK:
                accepted += 1
        print(json.dumps({"operation": "validate", "status": status}), flush=True)
        self.reply(status, {"valid": status == 200, "durable": False})


def main():
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    server.daemon_threads = False

    def stop(*_):
        if DRAINING.is_set():
            return
        DRAINING.set()

        def drain():
            time.sleep(5)
            server.shutdown()

        threading.Thread(target=drain, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    with server:
        server.serve_forever()


if __name__ == "__main__":
    main()
