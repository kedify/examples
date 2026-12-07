"""Emit isolated ScaledObjects and finite external and CPU demand for ceiling review."""
import argparse
import json

NS = "insights-step2-ceiling"
IMAGE = "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"

# Give the control and the reviewed CPU service the same bounded request rate.
SIGNAL = """
import http.server, json, threading, time, urllib.request
end = time.monotonic() + 3600
class Signal(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        depth = (35, 37, 38)[int(time.time() // 20) % 3] if time.monotonic() < end else 0
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({'depth': depth}).encode())
    def log_message(self, *args): pass
def drive(host):
    while time.monotonic() < end:
        start = time.monotonic()
        try:
            with urllib.request.urlopen('http://' + host + ':8080/work', timeout=1) as r:
                r.read()
        except OSError:
            time.sleep(2)
        period = (.109, .098, .089)[int(time.time() // 60) % 3]
        time.sleep(max(0, period - (time.monotonic() - start)))
for host in ('insights-step2-cpu', 'insights-step2-cpu-reviewed'):
    threading.Thread(target=drive, args=(host,), daemon=True).start()
http.server.ThreadingHTTPServer(('', 8080), Signal).serve_forever()
"""
WORKER = """
import http.server, time
class Worker(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/work':
            end = time.process_time() + .012
            while time.process_time() < end: pass
        self.send_response(200)
        self.end_headers()
    def log_message(self, *args): pass
http.server.HTTPServer(('', 8080), Worker).serve_forever()
"""


def resource(api, kind, name, **fields):
    return dict(apiVersion=api, kind=kind, metadata=dict(namespace=NS, name=name), **fields)


def deployment(name, program, replicas=1):
    labels = {"app": name}
    container = dict(name="worker", image=IMAGE, command=["python", "-u", "-c", program],
                     resources=dict(requests=dict(cpu="100m", memory="24Mi"),
                                    limits=dict(cpu="250m", memory="48Mi")),
                     readinessProbe=dict(tcpSocket=dict(port=8080), periodSeconds=2))
    return resource("apps/v1", "Deployment", name, spec=dict(
        replicas=replicas, selector=dict(matchLabels=labels), template=dict(metadata=dict(labels=labels),
        spec=dict(automountServiceAccountToken=False, terminationGracePeriodSeconds=1, containers=[container]))))


def service(name):
    return resource("v1", "Service", name, spec=dict(selector=dict(app=name),
                    ports=[dict(name="http", port=8080, targetPort=8080)]))


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--reviewed", action="store_true", help="Emit independent workers with the reviewed ceilings.")
args = parser.parse_args()
signal = "insights-step2-ceiling-signal"
items = [] if args.reviewed else [
    dict(apiVersion="v1", kind="Namespace", metadata=dict(name=NS, labels={"insights.kedify.io/scrape": "true"})),
    service(signal), deployment(signal, SIGNAL)]
for label in (("external", "cpu") if args.reviewed else ("external", "cpu", "control")):
    name = "insights-step2-" + label + ("-reviewed" if args.reviewed else "")
    cpu = label == "cpu"
    trigger = (dict(type="cpu", metricType="Utilization", metadata=dict(value="50")) if cpu else
               dict(type="metrics-api", metricType="AverageValue", metadata=dict(
                   url=f"http://{signal}.{NS}.svc:8080/depth", valueLocation="depth", targetValue="10")))
    maximum = (3 if cpu else 4) if args.reviewed else 2
    owner = resource("keda.sh/v1alpha1", "ScaledObject", name, spec=dict(
        scaleTargetRef=dict(name=name), minReplicaCount=1, maxReplicaCount=maximum, pollingInterval=5,
        advanced=dict(horizontalPodAutoscalerConfig=dict(behavior=dict(scaleDown=dict(stabilizationWindowSeconds=0)))),
        triggers=[trigger]))
    if label in ("external", "control"):
        del owner["spec"]["advanced"]
    if label != "control":
        owner["metadata"]["annotations"] = {"insights.kedify.io/max-safe-replicas": "4"}
    items.extend([deployment(name, WORKER), owner])
    if cpu:
        items.append(service(name))
print(json.dumps(dict(apiVersion="v1", kind="List", items=items)))
