"""Run live-mode KEDR on the synthetic two-A100 control using loopback APIs."""
import argparse
import datetime
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

data = json.loads(Path(__file__).with_name("gpu-controls.json").read_text())
ns, name = data["namespace"], data["workload"]
ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
start = ago.isoformat().replace("+00:00", "Z")
container = {"name": "app", "image": "fixture:1", "resources": {"limits": {"nvidia.com/gpu": "2", "memory": "256Mi"}, "requests": {"memory": "96Mi"}}}
labels = {"app": name, "pod-template-hash": "r1"}
spec = {"containers": [container]}
template = {"metadata": {"labels": labels}, "spec": spec}


def resource(kind, obj_name, uid, owner=None, **fields):
    metadata = {"name": obj_name, "namespace": ns, "uid": uid, "labels": labels,
                "generation": 1, "creationTimestamp": start,
                "annotations": {"deployment.kubernetes.io/revision": "1"}}
    if owner:
        metadata["ownerReferences"] = [dict(kind=owner["kind"], name=owner["metadata"]["name"],
            uid=owner["metadata"]["uid"], controller=True, apiVersion="apps/v1")]
    return dict(apiVersion="v1" if kind == "Pod" else "apps/v1", kind=kind, metadata=metadata, **fields)


deployment = resource("Deployment", name, data["workloadUID"],
    spec={"selector": {"matchLabels": {"app": name}}, "template": template}, status={"observedGeneration": 1})
rs = resource("ReplicaSet", name + "-r1", "rs-gpu", deployment, spec={"template": template})
pod = resource("Pod", name + "-worker", data["podUID"], rs, spec=spec,
    status={"phase": "Running", "containerStatuses": [{"name": "app", "containerID": "containerd://fixture",
    "state": {"running": {"startedAt": start}}}]})
objects = {"deployments": ("Deployment", [deployment]), "replicasets": ("ReplicaSet", [rs]),
    "pods": ("Pod", [pod]), "horizontalpodautoscalers": ("HorizontalPodAutoscaler", []), "jobs": ("Job", [])}


def matrix(at):
    identity = {"__name__": "kedify_insights_runtime_sample", "namespace": ns, "container": "app",
                "podUID": data["podUID"]}
    result = []
    def add(source, signal, value, **extra):
        result.append({"metric": {**identity, "signal": signal, "source": source, **extra},
            "values": [[at - offset, str(value)] for offset in range(960, -1, -60)]})
    add("kubernetes", "allocation", data["allocation"], profile="nvidia.com/gpu")
    for d in data["devices"]:
        for signal in ("utilization", "framebuffer_used", "framebuffer_total", "exclusive"):
            add("device-inventory" if signal == "exclusive" else "dcgm", signal, d[signal],
                deviceUUID=d["uuid"], profile=data["profile"])
    for signal in ("throughput", "queue"):
        add("serving", signal, data[signal])
    add("verified-canary", "single_device_capacity", data["single_device_capacity"], profile=data["profile"],
        workloadUID=data["workloadUID"], workloadRevision=data["revision"])
    add("verified-history", "representative_peak", data["representative_peak"], profile=data["profile"],
        workloadUID=data["workloadUID"], workloadRevision=data["revision"])
    return result


class Reads(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path.startswith("/prom/"):
            params = parse_qs(path.query)
            q = params.get("query", [""])[0]
            at = float(params.get("time", [time.time()])[0])
            result, kind = [], "matrix"
            if "kedify_insights_runtime_sample" in q:
                result = matrix(at)
            elif "vector(1)" in q:
                kind, result = "vector", [{"metric": {}, "value": [at, "1"]}]
            body = {"status": "success", "data": {"result": result, "resultType": kind}}
        else:
            plural = path.path.rsplit("/", 1)[-1]
            if plural not in objects:
                self.send_error(404)
                return
            kind, items = objects[plural]
            version = "v1" if path.path.startswith("/api/") else "/".join(path.path.split("/")[2:4])
            body = {"apiVersion": version, "kind": kind + "List", "metadata": {}, "items": items}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kedr", help="Path to the KEDR executable with runtime guidance")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Reads) as server:
        url = "http://127.0.0.1:" + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        config = Path(temp, "config")
        config.write_text(json.dumps({"apiVersion":"v1","kind":"Config","clusters":[{"name":ns,"cluster":{"server":url}}],
            "contexts":[{"name":ns,"context":{"cluster":ns,"user":ns}}],"current-context":ns,"users":[{"name":ns,"user":{}}]}))
        output = Path(temp, "report.json")
        subprocess.run([args.kedr, "simple", "--kubeconfig", str(config), "--context", ns, "--namespace", ns,
            "--resource", "Deployment", "--prometheus-url", url + "/prom", "--runtime-guidance", "--quiet",
            "--no-save", "--formatter", "json", "--fileoutput", str(output)], check=True, stdout=subprocess.DEVNULL)
        finding = json.loads(output.read_text())["scans"][0]["object"]["runtimeGuidance"][0]
        print(json.dumps({"control": "synthetic", "workload": name, "finding": finding}, indent=2))
        if finding["state"] != "proposal" or finding["proposed"] != 1 or finding["resourceHours"] != .5:
            raise SystemExit("Expected the two-to-one advisory and 0.5 GPU-hours")


if __name__ == "__main__":
    main()
