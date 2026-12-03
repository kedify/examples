"""Bounded in-cluster request generator. Log completed requests with verified backend identity."""
import argparse
import collections
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIX = "insights-step2-"
PROXY = {"http": "kedify-proxy",
         "envoy": PREFIX + "http-traffic-proxy"}
counts = collections.Counter()
completions = collections.defaultdict(collections.deque)
lock = threading.Lock()


class RateHandler(BaseHTTPRequestHandler):
    """Report observed successful throughput from the client, separately from the proxy."""

    def do_GET(self):
        name = self.path.removeprefix("/rate/")
        if self.path != "/rate/" + name or name not in (PREFIX + "http-rate", PREFIX + "envoy-rate"):
            self.send_error(404)
            return
        with lock:
            samples = completions[name]
            cutoff = time.monotonic() - 12
            while samples and samples[0] < cutoff:
                samples.popleft()
            body = json.dumps({"rate": len(samples) / 12}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def request(kind, case, path):
    name = PREFIX + kind + "-" + case
    conn = http.client.HTTPConnection(PROXY[kind], 8080, timeout=50)
    result = "error"
    try:
        conn.request("GET", path, headers={"Host": name + ".test"})
        response = conn.getresponse()
        body = response.read(256)
        result = "ok" if response.status == 200 and body == name.encode() else f"unexpected-{response.status}"
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()
        with lock:
            counts[name, result] += 1
            if case == "rate" and result == "ok":
                samples = completions[name]
                now = time.monotonic()
                while samples and samples[0] < now - 12:
                    samples.popleft()
                samples.append(now)
    return result == "ok"


def run(kind, case, lane, start, end):
    while time.monotonic() < end:
        now = time.monotonic()
        elapsed = now - start
        high = int(elapsed // 24) % 2
        if case in ("concurrent", "comparison"):
            if lane < 10 + high:
                if not request(kind, case, "/wait"):
                    time.sleep(1)
            else:
                time.sleep(.2)
            continue
        if case == "cold":
            # Keep one request in flight as it wakes and serves. Leave an idle gap.
            if elapsed % 160 < 48:
                if not request(kind, case, "/wait"):
                    time.sleep(1)
            else:
                time.sleep(.2)
            continue
        rate = 14 + high if case == "rate" else 1
        request(kind, case, "/")
        time.sleep(max(0, now + 1 / rate - time.monotonic()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=1800, choices=range(60, 3601), metavar="60-3600")
    parser.add_argument("--comparison", action="store_true")
    args = parser.parse_args()
    start = time.monotonic()
    if not args.comparison:
        server = ThreadingHTTPServer(("", 8081), RateHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    for kind in PROXY:
        cases = ["comparison"] if args.comparison else ["rate", "concurrent", "floor"]
        if kind == "http" and not args.comparison:
            cases.append("cold")
        for case in cases:
            for lane in range(11 if case in ("concurrent", "comparison") else 1):
                threading.Thread(target=run, args=(kind, case, lane, start, start + args.seconds), daemon=True).start()
    while time.monotonic() < start + args.seconds:
        time.sleep(min(20, max(0, start + args.seconds - time.monotonic())))
        with lock:
            print(json.dumps({f"{name}/{status}": count for (name, status), count in sorted(counts.items())}), flush=True)
