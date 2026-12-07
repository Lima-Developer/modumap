"""Local read-only HTTP server for the UI. Binds to 127.0.0.1 only."""

from __future__ import annotations

import mimetypes
import webbrowser
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

WEB_DIST = Path(__file__).parent / "web_dist"
DATA_FILES = {"graph.json", "contexts.json", "plan.json"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; "
        "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    ),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "modumap"
    sys_version = ""

    def __init__(self, *args, data_dir: Path, web_dir: Path, **kwargs):
        self.data_dir = data_dir
        self.web_dir = web_dir
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - stdlib signature
        return

    def _send(self, status: int, body: bytes, ctype: str, cache: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600" if cache else "no-store")
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, path: Path, cache: bool = False) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain; charset=utf-8")
            return
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send(HTTPStatus.OK, body, ctype, cache)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        raw = unquote(urlparse(self.path).path)
        if raw.startswith("/data/"):
            name = raw[len("/data/") :]
            if name not in DATA_FILES:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain; charset=utf-8")
                return
            self._file(self.data_dir / name)
            return
        rel = raw.lstrip("/") or "index.html"
        candidate = (self.web_dir / rel).resolve()
        if not candidate.is_relative_to(self.web_dir) or not candidate.is_file():
            candidate = self.web_dir / "index.html"  # SPA fallback, never outside web_dir
        self._file(candidate, cache="/assets/" in raw)

    def do_POST(self) -> None:  # noqa: N802
        self._send(HTTPStatus.METHOD_NOT_ALLOWED, b"read-only", "text/plain; charset=utf-8")

    do_PUT = do_DELETE = do_PATCH = do_POST


def serve(data_dir: Path, port: int = 7420, open_browser: bool = True, on_ready=None) -> None:
    web_dir = WEB_DIST.resolve()
    if not (web_dir / "index.html").is_file():
        raise FileNotFoundError(str(web_dir))
    handler = partial(Handler, data_dir=data_dir.resolve(), web_dir=web_dir)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    if on_ready:
        on_ready(url)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
