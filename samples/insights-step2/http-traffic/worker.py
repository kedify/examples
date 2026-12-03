"""Small identified HTTP backend. /wait holds a real request open for four seconds."""
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

START = time.monotonic()
NAME = os.environ["WORKLOAD"]
READY_AFTER = int(os.environ.get("READY_AFTER", "0"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path == "/wait":
            time.sleep(4)
        ready = self.path != "/ready" or (
            time.monotonic() - START >= READY_AFTER and not os.path.exists("/tmp/unready"))
        body = NAME.encode()
        self.send_response(200 if ready else 503)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 64


Server(("", 8080), Handler).serve_forever()
