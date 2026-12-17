"""Keep the original test bookmark pointing at the deployed GNOME desktop."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys


class Entry(BaseHTTPRequestHandler):
    def do_HEAD(self):
        if self.path not in ("/", "/index.html"):
            return self.send_error(404)
        self.send_response(302)
        self.send_header("Location", sys.argv[3])
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_HEAD


if __name__ == "__main__":
    ThreadingHTTPServer((sys.argv[1], int(sys.argv[2])), Entry).serve_forever()
