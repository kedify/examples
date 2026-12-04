#!/usr/bin/env python3
"""Read the scoped lab workload status and one aligned Prometheus evaluation."""
import argparse
import json
import re
import time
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


def collector_values(query, identity, instant):
    selector = f'job="insights-step6-jvm",{identity},__name__=~"jvm_gc_collection_seconds_(count|sum)"'
    rows = query("{" + selector + "}", instant)
    values = {name: {} for name in GC}
    for row in rows:
        metric = row["metric"]
        field = "count" if metric["__name__"].endswith("_count") else "seconds"
        require(metric["gc"] in values and field not in values[metric["gc"]], "ambiguous GC beans")
        number = float(row["value"][1])
        require(number >= 0 and (field != "count" or number.is_integer()), "invalid GC counter")
        values[metric["gc"]][field] = int(number) if field == "count" else number
    require(all(v.keys() == {"count", "seconds"} for v in values.values()), "missing GC count/sum")
    require(any(v["count"] and v["seconds"] > 0 for v in values.values()), "waiting for a measured pause")
    return values


def compare_gc_log(kubectl, pod, query, identity):
    # A pause can land between a scrape and log read. Retry against the next scrape.
    phase_to_bean = {"Young": "G1 Young Generation", "Full": "G1 Old Generation",
                     "Remark": "G1 Concurrent GC", "Cleanup": "G1 Concurrent GC"}
    for attempt in range(3):
        raw = collector_values(query, identity, datetime.now(timezone.utc))
        log = subprocess.check_output([*kubectl, "logs", pod, "-c", "app", "--limit-bytes=1048576"], text=True)
        require("Using G1" in log, "need the G1 log from process start")
        pauses = {name: [] for name in GC}
        cycles = []
        for line in log.splitlines():
            if match := re.search(r"GC\(\d+\) Concurrent Mark Cycle ([0-9.]+)ms$", line):
                cycles.append(float(match[1]))
            if " Pause " in line:
                match = re.search(r"GC\(\d+\) Pause (\w+) .* ([0-9.]+)ms$", line)
                require(match and match[1] in phase_to_bean, f"unmapped GC pause: {line}")
                pauses[phase_to_bean[match[1]]].append(float(match[2]))
        if all(len(pauses[name]) == values["count"] for name, values in raw.items()):
            for name, values in raw.items():
                # MXBeans truncate cumulative time to milliseconds. The GC log clock
                # surrounds the management scope and prints milliseconds to 3 decimals.
                delta_ms = abs(values["seconds"] * 1000 - sum(pauses[name]))
                require(delta_ms <= 1 + 0.1 * values["count"], f"{name}: pause duration differs by {delta_ms:.3f} ms")
            return {"beans": raw, "loggedPauseMilliseconds": {n: round(sum(v), 3) for n, v in pauses.items()},
                    "concurrentMarkCycleMilliseconds": cycles}
        if attempt < 2:
            time.sleep(11)
    raise ValueError(f"{pod}: GC log and scrape counts disagree")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True)
    parser.add_argument("--prometheus", required=True)
    parser.add_argument("--kubeconfig")
    parser.add_argument("--check-pauses", action="store_true", help="compare stock counters with fixture GC logs")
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

    def query(expression, instant=timestamp):
        params = urllib.parse.urlencode({"query": expression, "time": instant.timestamp()})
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
        observed = query(f"timestamp({raw_gc})")
        coverage = query(f"count_over_time({raw_gc}[4m])")
        item["collectorSampleTimes"] = {r["metric"]["gc"]: float(r["value"][1]) for r in observed}
        item["collectorSamplesInFourMinutes"] = {r["metric"]["gc"]: int(r["value"][1]) for r in coverage}
        require(all(0 <= timestamp.timestamp() - t < 30 for t in item["collectorSampleTimes"].values())
                and item["collectorSamplesInFourMinutes"].keys() == GC
                and min(item["collectorSamplesInFourMinutes"].values()) >= 22, f"{name}: collector coverage")
        item["runtime"] = values
        item["collectors"] = collector_values(query, identity, timestamp)
        if args.check_pauses:
            item["pauseCrossCheck"] = compare_gc_log(kubectl, meta["name"], query, identity)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
