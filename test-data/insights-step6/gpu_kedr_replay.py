"""Run live-mode KEDR on the synthetic GPU controls using loopback APIs."""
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

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("kedr", help="Path to the KEDR executable with runtime guidance")
cases = {
    "a100": ("gpu-controls.json", "proposal"),
    "t4": ("gpu-t4-controls.json", "proposal"),
    "t4-missing-history": ("gpu-t4-controls.json", "held"),
    "amd-whole": ("gpu-amd-controls.json", "observed"),
    "amd-missing-total": ("gpu-amd-controls.json", "held"),
    "amd-partition": ("gpu-amd-controls.json", "held"),
}
parser.add_argument("--case", choices=cases, default="a100")
args = parser.parse_args()
fixture, expected_state = cases[args.case]
data = json.loads(Path(__file__).with_name(fixture).read_text())
if args.case == "t4-missing-history":
    del data["representative_peak"]
if args.case == "amd-missing-total":
    del data["devices"][0]["framebuffer_total"]
if args.case == "amd-partition":
    # The direct collector drops CPX device measurements but reports reachability.
    data["devices"] = []
gpu_resource = data.get("resource", "nvidia.com/gpu")
ns, name = data["namespace"], data["workload"]
ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
start = ago.isoformat().replace("+00:00", "Z")
container = {"name": "app", "image": "fixture:1", "resources": {"limits": {gpu_resource: str(data["allocation"]), "memory": "256Mi"}, "requests": {"memory": "96Mi"}}}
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
pod = resource("Pod", name + "-worker", data["podUID"], rs, spec={**spec, "nodeName": "insights-step6-worker-node"},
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
    add("kubernetes", "allocation", data["allocation"], profile=gpu_resource)
    if data.get("source") == "amd-device-metrics":
        add("amd-collector", "node_reporting", 1, node=pod["spec"]["nodeName"])
    for d in data["devices"]:
        for signal in ("utilization", "framebuffer_used", "framebuffer_total", "exclusive"):
            if signal in d:
                add("device-inventory" if signal == "exclusive" else data.get("source", "dcgm"),
                    signal, d[signal], deviceUUID=d["uuid"], profile=data["profile"])
    for signal in ("throughput", "queue"):
        if signal in data:
            add("serving", signal, data[signal])
    for signal, source in (("single_device_capacity", "verified-canary"), ("representative_peak", "verified-history")):
        if signal in data:
            add(source, signal, data[signal], profile=data["profile"],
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
                self.server.runtime_input = result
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
    with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Reads) as server:
        server.runtime_input = []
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
        if finding["state"] != expected_state:
            raise SystemExit(f"Expected {expected_state}")
        if args.case == "amd-partition":
            missing = finding.get("missing", [])
            if "one attributed AMD device UUID per allocated GPU" not in missing or any("invalid" in item.lower() for item in missing):
                raise SystemExit(f"Expected a missing attributed AMD device, got {missing}")
            # KEDR evaluates device evidence; node coverage is a managed inspector diagnostic.
            delivered = [row for row in server.runtime_input if row["metric"]["source"] == "amd-collector"]
            if len(delivered) != 1:
                raise SystemExit("Missing partition exporter coverage in the response consumed by KEDR")
            diagnostic = delivered[0]
            labels = diagnostic["metric"]
            if (labels["signal"], labels["node"], labels["podUID"], labels["container"]) != (
                    "node_reporting", pod["spec"]["nodeName"], data["podUID"], "app"):
                raise SystemExit("Incorrect partition exporter scope")
            if not all(value == "1" for _, value in diagnostic["values"]):
                raise SystemExit("Partition input must retain exporter reachability")
        if args.case in ("amd-missing-total", "amd-partition"):
            if "resourceHours" in finding:
                raise SystemExit("Held AMD observation unexpectedly reports physical GPU-hours")
        elif finding.get("resourceHours") != data["allocation"] * .25:
            raise SystemExit("Expected measured GPU-hours in the 15-minute window")
        if expected_state == "proposal" and finding.get("proposed") != 1:
            raise SystemExit("Expected the same-profile two-to-one advisory")
        if expected_state != "proposal" and "proposed" in finding:
            raise SystemExit("A held or observed control must not propose a new allocation")
        if expected_state == "proposal" and data["profile"] not in finding["summary"]:
            raise SystemExit("Missing same-profile canary target")
        if data.get("source") == "amd-device-metrics":
            measured = sorted((r["device"], r["podUID"], r["profile"], r["signal"], r["last"])
                              for r in finding["readings"] if r["source"] == data["source"])
            expected = sorted((dev["uuid"], data["podUID"], data["profile"], signal, value)
                              for dev in data["devices"] for signal, value in dev.items() if signal != "uuid")
            if measured != expected:
                raise SystemExit("Unexpected AMD attribution or readings")


if __name__ == "__main__":
    main()
