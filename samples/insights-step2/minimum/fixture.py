"""Generate independent cold-start, warm-worker and CPU minimum comparisons."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = "insights-step2-minimum-lab"
SIGNAL = "insights-step2-signal"


def resources(scenario, *args):
    output = subprocess.check_output([sys.executable, ROOT / scenario / "fixture.py", *args])
    return {(r["kind"], r["metadata"]["name"]): r for r in json.loads(output)["items"]}


def named(template, name):
    """Update resource names, service selectors, pod labels and scaleTargetRef together."""
    old = template["metadata"]["name"]
    return json.loads(json.dumps(template).replace(old, name))


cold = resources("cooldown")
cpu = resources("ceiling")
namespace = cold["Namespace", "insights-step2-cooldown"]
namespace["metadata"]["name"] = NAMESPACE
items = [namespace, cold["Service", SIGNAL], cold["Deployment", SIGNAL]]

for queue, minimum in [("warm", 0), ("regular", 0), ("always", 1)]:
    name = "insights-step2-" + queue
    worker = named(cold["Deployment", "insights-step2-redis"], name)
    worker["spec"]["replicas"] = minimum
    container = worker["spec"]["template"]["spec"]["containers"][0]
    container["command"] = ["sh", "-ec", f"""
sleep 24
touch /tmp/serving
while true; do
    item=$(redis-cli --raw -h {SIGNAL} blpop {queue} 3)
    if [ -n "$item" ]; then
        redis-cli -h {SIGNAL} incr {queue}-claims >/dev/null
        sleep 1
    fi
done"""]
    container["readinessProbe"] = dict(exec=dict(command=["test", "-e", "/tmp/serving"]),
                                       periodSeconds=1, failureThreshold=1)
    owner = named(cold["ScaledObject", "insights-step2-redis"], name)
    spec = owner["spec"]
    spec.update(minReplicaCount=minimum, maxReplicaCount=3, pollingInterval=10, cooldownPeriod=35)
    spec["triggers"][0]["metadata"].update(listName=queue, listLength="100", activationListLength="0")
    items.extend([worker, owner])

for label, count in [("reduce", 3), ("two", 2)]:
    name = "insights-step2-" + label
    for kind in ["Service", "Deployment", "ScaledObject"]:
        obj = named(cpu[kind, "insights-step2-cpu"], name)
        if kind == "Deployment":
            obj["spec"]["replicas"] = count
        if kind == "ScaledObject":
            obj["metadata"].pop("annotations", None)
            obj["spec"].update(minReplicaCount=count, maxReplicaCount=6)
            obj["spec"]["triggers"][0]["metadata"]["value"] = "95"
        items.append(obj)

load = named(cpu["Deployment", "insights-step2-ceiling-signal"], "insights-step2-load")
command = load["spec"]["template"]["spec"]["containers"][0]["command"]
command[-1] = (command[-1].replace("insights-step2-cpu-reviewed", "insights-step2-two")
               .replace("insights-step2-cpu", "insights-step2-reduce")
               .replace("(.109, .098, .089)", "(.22, .15, .105)")
               .replace("time.time() // 60", "time.time() // 40"))
items.append(load)
items.extend(resources("cooldown", "--floor").values())

for item in items:
    if item["kind"] != "Namespace":
        item["metadata"]["namespace"] = NAMESPACE
    if item["kind"] == "ScaledObject":
        for trigger in item["spec"]["triggers"]:
            metadata = trigger["metadata"]
            for field in ("address", "url"):
                if field in metadata:
                    metadata[field] = metadata[field].replace(".insights-step2-cooldown.svc", f".{NAMESPACE}.svc")

print(json.dumps(dict(apiVersion="v1", kind="List", items=items)))
