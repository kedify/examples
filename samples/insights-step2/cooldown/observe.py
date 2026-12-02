"""Record only the two synthetic Deployments and ScaledObjects in this experiment."""
import argparse
import datetime
import json
import subprocess
import time

parser = argparse.ArgumentParser()
parser.add_argument("--kubeconfig", required=True)
parser.add_argument("--seconds", type=int, default=365)
args = parser.parse_args()
kubectl = ["kubectl", "--kubeconfig", args.kubeconfig, "--context", "kedify-rightsizing-lab",
           "-n", "insights-step2-cooldown", "get", "deploy,so", "-o", "json", "--request-timeout=5s"]
end = time.monotonic() + args.seconds
while time.monotonic() < end:
    start = time.monotonic()
    objs = json.loads(subprocess.check_output(kubectl))["items"]
    records = {}
    for obj in objs:
        name = obj["metadata"]["name"]
        if name not in ("insights-step2-redis", "insights-step2-metrics-api",
                        "insights-step2-redis-reviewed", "insights-step2-metrics-api-reviewed"):
            continue
        row = records.setdefault(name, {})
        status = obj.get("status", {})
        if obj["kind"] == "Deployment":
            row.update(desired=obj["spec"]["replicas"], ready=status.get("readyReplicas", 0),
                       replicas=status.get("replicas", 0))
        else:
            row.update(active=next((x["status"] for x in status.get("conditions", []) if x["type"] == "Active"), None),
                       lastActive=status.get("lastActiveTime"), cooldown=obj["spec"]["cooldownPeriod"])
    print(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "workloads": records}), flush=True)
    time.sleep(max(0, 2 - (time.monotonic() - start)))
