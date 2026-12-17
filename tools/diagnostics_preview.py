#!/usr/bin/env python3
"""Serve the built OJO prototype and one manual SSH check at a time on loopback."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import urlsplit

from ssh_check import DEVICES, make_report

DIST = Path(__file__).resolve().parents[1] / "web/prototype/dist"


class PreviewHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def reply(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.authority:
            return self.send_error(403)
        if urlsplit(self.path).path in ("/", "/index.html"):
            html = (DIST / "index.html").read_bytes().replace(
                b"</head>", b'<meta name="sc-ssh-check" content="/api/ssh-check"></head>', 1)
            return self.reply(200, html, "text/html; charset=utf-8")
        super().do_GET()

    def do_POST(self):
        if self.path != "/api/ssh-check":
            return self.send_error(404)
        if (self.headers.get("Host") != self.server.authority
                or self.headers.get("Origin") != "http://" + self.server.authority):
            return self.send_error(403)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 256:
                raise ValueError
            self.connection.settimeout(5)
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict) or set(payload) != {"target"} or payload["target"] not in DEVICES:
                raise ValueError
        except (OSError, ValueError, UnicodeError):
            return self.send_error(400)
        if not self.server.check_lock.acquire(blocking=False):
            return self.send_error(409)
        try:
            report = make_report(payload["target"])
            self.reply(200, json.dumps(report).encode(), "application/json")
        finally:
            self.server.check_lock.release()


def main():
    if not (DIST / "index.html").is_file():
        raise SystemExit("请先构建 web/prototype 的 OJO 原型包。")
    handler = partial(PreviewHandler, directory=str(DIST))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.authority = f"127.0.0.1:{server.server_port}"
        server.check_lock = threading.Lock()
        print(f"SSH 诊断预览 http://{server.authority}/#diagnostics", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
