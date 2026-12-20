"""Gather frontend server (stdlib only): serves public/ and generates js/config.js.

Environment:
    API_URL         backend base URL (default http://localhost:8000)
    NEON_AUTH_URL   Neon Auth URL; empty = no accounts (demo mode)
    PORT            default 8765
Both URLs are public by design.
"""
import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent / "public"


def config_js():
    cfg = {
        "API_URL": os.environ.get("API_URL", "http://localhost:8000").rstrip("/"),
        "NEON_AUTH_URL": os.environ.get("NEON_AUTH_URL", "").rstrip("/"),
    }
    return f"window.GATHER_CONFIG = {json.dumps(cfg)};\n".encode("utf-8")


class Handler(SimpleHTTPRequestHandler):
    timeout = 30
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript; charset=utf-8",
                      ".css": "text/css; charset=utf-8",
                      ".html": "text/html; charset=utf-8"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def do_GET(self):
        if self.path.split("?")[0] != "/js/config.js":
            return super().do_GET()
        body = config_js()
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    port = int(os.environ.get("PORT", "8765"))
    print(f"Gather frontend on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), partial(Handler, directory=str(PUBLIC))).serve_forever()


if __name__ == "__main__":
    main()
