#!/usr/bin/env python3
"""Read the scoped lab workload status and one aligned Prometheus evaluation."""
import argparse
import json
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime, timezone

NS = "insights-step6-jvm-g1"
SCENARIOS = {
    "healthy": ("insights-step6-jvm-g1-healthy", 128 << 20),
    "mismatch": ("insights-step6-jvm-g1-mismatch", 512 << 20),
    "startup": ("insights-step6-jvm-startup-failure", None),
}
GC = {"G1 Young Generation", "G1 Old Generation", "G1 Concurrent GC"}
JVM = {"heap_used", "heap_committed", "heap_max", "nonheap_used", "direct_used", "gc_fraction"}
CGROUP = {"container_used", "container_working_set", "container_limit"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True)
    parser.add_argument("--prometheus", required=True)
    parser.add_argument("--kubeconfig")
    args = parser.parse_args()
    kubectl = ["kubectl", "--context", args.context, "-n", NS]
    if args.kubeconfig:
        kubectl.extend(["--kubeconfig", args.kubeconfig])

    def get(kind):
        return json.loads(subprocess.check_output([*kubectl, "get", kind, "-o", "json"]))["items"]

    deployments = {item["metadata"]["name"]: item for item in get("deployments")}
    replicas = {item["metadata"]["uid"]: item for item in get("replicasets")}
    pods = get("pods")
    timestamp = datetime.now(timezone.utc)

    def query(expression):
        params = urllib.parse.urlencode({"query": expression, "time": timestamp.timestamp()})
        url = args.prometheus.rstrip("/") + "/api/v1/query?" + params
        with urllib.request.urlopen(url, timeout=15) as response:
            result = json.load(response)
        require(result["status"] == "success", expression)
        return result["data"]["result"]

    report = {"namespace": NS, "observedAt": timestamp.isoformat(), "workloads": {}}
    for scenario, (name, heap_max) in SCENARIOS.items():
        deployment = deployments[name]
        owned = [p for p in pods if p["metadata"]["labels"].get("app") == name
                 and not p["metadata"].get("deletionTimestamp")]
        require(len(owned) == 1, f"{name}: expected one current Pod")
        pod = owned[0]
        meta = pod["metadata"]
        rs = replicas[meta["ownerReferences"][0]["uid"]]
        require(rs["metadata"]["ownerReferences"][0]["uid"] == deployment["metadata"]["uid"], name)
        status = next(c for c in pod["status"]["containerStatuses"] if c["name"] == "app")
        identity = f'namespace="{NS}",container="app",podUID="{meta["uid"]}"'
        up = query(f'up{{job="insights-step6-jvm",{identity}}}')
        require(len(up) == 1 and int(up[0]["value"][1]) == int(heap_max is not None), f"{name}: target health")
        samples = query(f"kedify_insights_runtime_sample{{{identity}}}")
        item = {"deployment": name, "deploymentUID": deployment["metadata"]["uid"],
                "replicaSet": rs["metadata"]["name"], "podUID": meta["uid"],
                "pod": meta["name"], "container": "app", "revision": meta["labels"]["pod-template-hash"],
                "ready": status["ready"], "restartCount": status["restartCount"]}
        container = next(c for c in pod["spec"]["containers"] if c["name"] == "app")
        item["configuredHeapFlags"] = [flag for flag in container["args"] if flag.startswith(("-Xms", "-Xmx"))]
        report["workloads"][scenario] = item
        if heap_max is None:
            ended = status.get("lastState", {}).get("terminated") or status["state"].get("terminated", {})
            require(not status["ready"] and status["restartCount"] >= 2 and ended.get("exitCode") == 1
                    and ended.get("reason") == "Error" and not samples, f"{name}: expected early VM failures")
            item.update(lastReason=ended["reason"], lastExitCode=ended["exitCode"])
            continue
        require(status["ready"] and status["restartCount"] == 0, f"{name}: expected uninterrupted JVM")
        values = {}
        for sample in samples:
            signal = sample["metric"]["signal"]
            require(signal not in values, f"{name}: duplicate {signal}")
            require(sample["metric"]["source"] == ("cgroup" if signal in CGROUP else "jvm-exporter"), signal)
            values[signal] = float(sample["value"][1])
        require(values.keys() == JVM | CGROUP, f"{name}: missing or unexpected signals: {values.keys()}")
        require(values["heap_used"] <= values["heap_committed"] <= values["heap_max"] == heap_max
                and values["container_limit"] == (256 << 20) and 0 <= values["gc_fraction"] <= 1,
                f"{name}: unexpected effective runtime limits")
        version = query(f'jvm_info{{job="insights-step6-jvm",{identity}}}')
        require(len(version) == 1 and version[0]["metric"]["version"] == "21.0.13.1+2-LTS", name)
        item["version"] = version[0]["metric"]["version"]
        raw_gc = f'jvm_gc_collection_seconds_sum{{job="insights-step6-jvm",{identity}}}'
        collectors = query(raw_gc)
        require({r["metric"]["gc"] for r in collectors} == GC, f"{name}: unexpected GC mapping")
        observed = query(f"timestamp({raw_gc})")
        coverage = query(f"count_over_time({raw_gc}[4m])")
        item["collectorSampleTimes"] = {r["metric"]["gc"]: float(r["value"][1]) for r in observed}
        item["collectorSamplesInFourMinutes"] = {r["metric"]["gc"]: int(r["value"][1]) for r in coverage}
        require(all(0 <= timestamp.timestamp() - t < 30 for t in item["collectorSampleTimes"].values())
                and item["collectorSamplesInFourMinutes"].keys() == GC
                and min(item["collectorSamplesInFourMinutes"].values()) >= 22, f"{name}: collector coverage")
        item["runtime"] = values
        item["collectorSeconds"] = {r["metric"]["gc"]: float(r["value"][1]) for r in collectors}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
