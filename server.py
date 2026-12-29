"""Tiny local HTTP server so the RipomDL Chrome extension can talk
to the app.

Runs on 127.0.0.1:8765 in a background thread. Only this computer
can reach it — nothing is exposed to the internet.

Endpoints:
  POST /add   JSON {"url": "https://..."}  -> adds the URL to the
              download list. Returns {"ok": true} or an error.
  GET  /ping  -> {"ok": true, "app": "RipomDL"} (the extension uses
              this for its "is the app running?" status line.)

The callback `on_add(url)` is called on the server thread, so the
UI must hand the URL over to the main thread (e.g. via
root.after(...)) — see main.py.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8765


def make_handler(on_add):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console clean
            pass

        def _send_json(self, code, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            # The extension runs on a web page origin; allow it.
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            if self.path.rstrip("/") == "/ping":
                self._send_json(200, {"ok": True, "app": "RipomDL"})
            else:
                self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            if self.path.rstrip("/") != "/add":
                self._send_json(404, {"ok": False, "error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b"{}"
                data = json.loads(raw.decode("utf-8"))
                url = (data.get("url") or "").strip()
                if not url:
                    self._send_json(400, {"ok": False, "error": "missing url"})
                    return
                if on_add:
                    on_add(url)
                self._send_json(200, {"ok": True})
            except Exception as exc:  # noqa: BLE001
                self._send_json(400, {"ok": False, "error": str(exc)})

    return Handler


def start_server(on_add):
    """Start the server in a daemon thread. Returns the server object."""
    server = ThreadingHTTPServer((HOST, PORT), make_handler(on_add))
    thread = threading.Thread(target=server.serve_forever, daemon=True,
                              name="ripomdl-server")
    thread.start()
    return server
