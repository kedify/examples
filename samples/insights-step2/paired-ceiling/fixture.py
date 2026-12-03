"""Generate the isolated two-trigger ceiling experiment, including its budget control."""
import json

NS = "insights-step2-paired-ceiling"
SIGNAL = "insights-step2-pair-signal"
IMAGE = "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
SERVER = """
import http.server, json, queue, threading, time
work = queue.Queue()
def workload():
    while time.monotonic() < end:
        desired = (35, 38, 36)[int(time.time() // 20) % 3]
        while work.qsize() < desired:
            work.put(1)
        while work.qsize() > desired:
            work.get()
        time.sleep(2)
end = time.monotonic() + 3600
threading.Thread(target=workload, daemon=True).start()
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        demand = (35, 38, 36)[int(time.time() // 20) % 3] if time.monotonic() < end else 0
        data = json.dumps({'forecast': [{'yhat': demand, 'mape': 5}], 'depth': work.qsize() if time.monotonic() < end else 0}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *args): pass
http.server.HTTPServer(('', 8080), Handler).serve_forever()
"""


def resource(kind, name, spec):
    return dict(apiVersion="apps/v1" if kind == "Deployment" else "v1", kind=kind,
                metadata=dict(namespace=NS, name=name), spec=spec)


def deployment(name, command):
    labels = {"app": name}
    container = dict(name="worker", image=IMAGE, command=command,
                     resources=dict(requests=dict(cpu="20m", memory="24Mi"),
                                    limits=dict(cpu="100m", memory="48Mi")))
    return resource("Deployment", name, dict(
        replicas=1, selector=dict(matchLabels=labels), template=dict(metadata=dict(labels=labels),
        spec=dict(automountServiceAccountToken=False, containers=[container]))))


def service(name):
    return resource("Service", name, dict(selector=dict(app=name), ports=[dict(port=8080, targetPort=8080)]))


def fixtures():
    items = [
        dict(apiVersion="v1", kind="Namespace",
             metadata=dict(name=NS, labels={"insights.kedify.io/scrape": "true"})),
        deployment(SIGNAL, ["python", "-u", "-c", SERVER]),
        service(SIGNAL),
    ]
    trigger_pairs = [
        ("numeric", 4, "metrics-api"),
        ("control", 3, "metrics-api"),
        ("http", 4, "kedify-http"),
        ("envoy", 4, "kedify-envoy-http"),
    ]
    for suffix, budget, other in trigger_pairs:
        name = "insights-step2-pair-" + suffix
        if other == "kedify-http":
            metadata = dict(hosts=f"{name}.test", service=name, port="8080", scalingMetric="requestRate",
                            targetValue="10", trafficAutowire="false")
        elif other == "kedify-envoy-http":
            metadata = dict(externalProxyMetricKey=name, scalingMetric="requestRate", targetValue="10")
        else:
            metadata = dict(valueLocation="depth", targetValue="10", url=f"http://{SIGNAL}.{NS}.svc:8080/demand")
        owner = dict(
            apiVersion="keda.sh/v1alpha1",
            kind="ScaledObject",
            metadata=dict(namespace=NS, name=name, annotations={"insights.kedify.io/max-safe-replicas": str(budget)}),
            spec=dict(
                scaleTargetRef=dict(name=name), minReplicaCount=1, maxReplicaCount=2, pollingInterval=5,
                triggers=[forecast(), dict(type=other, metricType="AverageValue", metadata=metadata)],
            ),
        )
        items.extend([deployment(name, ["python", "-m", "http.server", "8080"]), service(name), owner])
    return items


def forecast():
    return dict(type="kedify-predictive", metricType="AverageValue", metadata=dict(
        modelName="pair-forecast", url=f"http://{SIGNAL}.{NS}.svc:8080/forecast", targetValue="10"))


if __name__ == "__main__":
    print(json.dumps(dict(apiVersion="v1", kind="List", items=fixtures())))
