#!/usr/bin/env python3
"""Render G1 test workloads and a namespaced Prometheus from the pinned Serial fixture."""
import copy
from pathlib import Path

import yaml


HERE = Path(__file__).parent
NAMESPACE = "insights-step6-jvm-g1"
IDENTITY = "namespace,container,podUID"
TARGET = f"job,instance,{IDENTITY}"
JOB = 'job="insights-step6-jvm",instance!=""'
COLLECTORS = ["G1 Young Generation", "G1 Old Generation", "G1 Concurrent GC"]
HEAPS = {
    "insights-step6-jvm-g1-healthy": ["-Xms64m", "-Xmx128m"],
    "insights-step6-jvm-g1-mismatch": ["-Xms64m", "-Xmx512m"],
    "insights-step6-jvm-startup-failure": ["-Xms128m", "-Xmx64m"],
}
METRICS = {
    "heap_used": f'jvm_memory_bytes_used{{{JOB},area="heap"}}',
    "heap_committed": f'jvm_memory_bytes_committed{{{JOB},area="heap"}}',
    "heap_max": f'jvm_memory_bytes_max{{{JOB},area="heap"}}',
    "nonheap_used": f'jvm_memory_bytes_used{{{JOB},area="nonheap"}}',
    "direct_used": f'jvm_buffer_pool_used_bytes{{{JOB},pool="direct"}}',
    "container_used": f'fixture_cgroup_memory_bytes{{{JOB}}}',
    "container_working_set": f'fixture_cgroup_working_set_bytes{{{JOB}}}',
    "container_limit": f'fixture_cgroup_limit_bytes{{{JOB}}}',
}


def fresh(series):
    return f"(time() - timestamp({series}) < 30)"


def expression(signal):
    up = f"up{{{JOB}}}"
    gates = [f"({up} == 1)", fresh(up)]
    if signal == "gc_fraction":
        rates = []
        for collector in COLLECTORS:
            series = f'jvm_gc_collection_seconds_sum{{{JOB},gc="{collector}"}}'
            window = f"{series}[4m]"
            rates.append(f"(rate({window}) and (count_over_time({window}) >= 22) "
                         f"and (resets({window}) == 0) and {fresh(series)})")
        value = " + ignoring(gc) ".join(rates)
        version = f'jvm_info{{{JOB},vendor="Eclipse Adoptium",version="21.0.13.1+2-LTS"}}'
        started = f"process_start_time_seconds{{{JOB}}}"
        gates.extend([fresh(version), f"((time() - {started} >= 240) and {fresh(started)})"])
    else:
        series = METRICS[signal]
        value = f"({series} and {fresh(series)})"
    qualified = f" and on({TARGET}) ".join([f"({value})", *gates])
    # The normalized series drops instance. Reject ambiguous identities before doing so.
    unique = f"count by({IDENTITY}) ({up}) == 1"
    return f"max by({IDENTITY}) ({qualified}) and on({IDENTITY}) ({unique})"


def workloads():
    namespace, source, base = yaml.safe_load_all((HERE / "jvm.yaml").read_text())
    namespace["metadata"]["name"] = NAMESPACE
    source["metadata"]["namespace"] = NAMESPACE
    yield namespace
    yield source
    for name, heaps in HEAPS.items():
        deployment = copy.deepcopy(base)
        deployment["metadata"].update(name=name, namespace=NAMESPACE)
        spec = deployment["spec"]
        template = spec["template"]
        spec["selector"]["matchLabels"]["app"] = name
        template["metadata"]["labels"]["app"] = name
        if name.endswith("startup-failure"):
            spec["strategy"] = {"type": "Recreate"}
        app = template["spec"]["containers"][0]
        app["args"] = ["-XX:+UseG1GC", "-Xlog:gc", *heaps, "-cp", "/work:/work/lib/*", "Fixture"]
        yield deployment


def prometheus():
    for resource in yaml.safe_load_all((HERE / "prometheus.yaml").read_text()):
        resource["metadata"]["namespace"] = NAMESPACE
        if resource["kind"] == "RoleBinding":
            for subject in resource["subjects"]:
                subject["namespace"] = NAMESPACE
        if resource["kind"] == "ConfigMap":
            data = resource["data"]
            config = yaml.safe_load(data["prometheus.yml"])
            job = config["scrape_configs"][0]
            job["kubernetes_sd_configs"][0]["namespaces"]["names"] = [NAMESPACE]
            job["relabel_configs"][0]["regex"] = "insights-step6-jvm-(g1-(healthy|mismatch)|startup-failure);app;metrics"
            rules = yaml.safe_load(data["rules.yml"])
            for rule in rules["groups"][0]["rules"]:
                rule["expr"] = expression(rule["labels"]["signal"])
            data["prometheus.yml"] = yaml.safe_dump(config, sort_keys=False)
            data["rules.yml"] = yaml.safe_dump(rules, sort_keys=False)
        yield resource


if __name__ == "__main__":
    print(yaml.safe_dump_all([*workloads(), *prometheus()], sort_keys=False), end="")
