"""Generate namespace-local HTTP and Envoy traffic validation resources."""
import argparse
import json
from pathlib import Path
from string import Template

NS = "insights-step2-http-traffic"
PREFIX = "insights-step2-"
PROXY = NS + "-proxy"
PYTHON = "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
HERE = Path(__file__).parent
FILES = {"name": "files", "mountPath": "/fixture", "readOnly": True}


def resource(api, kind, name, **fields):
    return dict(apiVersion=api, kind=kind, metadata=dict(namespace=NS, name=name), **fields)


def pod(container):
    return dict(automountServiceAccountToken=False, terminationGracePeriodSeconds=2,
                containers=[dict(volumeMounts=[FILES], **container)],
                volumes=[dict(name="files", configMap=dict(name=NS))])


def deployment(name, replicas, container):
    labels = {"app": name}
    return resource("apps/v1", "Deployment", name, spec=dict(replicas=replicas,
                    selector=dict(matchLabels=labels), template=dict(metadata=dict(labels=labels), spec=pod(container))))


def service(name):
    return resource("v1", "Service", name, spec=dict(selector={"app": name},
                    ports=[dict(name="http", port=8080, targetPort=8080)]))


def cluster(name, host, port):
    endpoint = dict(endpoint=dict(address=dict(socket_address=dict(address=host, port_value=port))))
    return dict(name=name, type="STRICT_DNS", connect_timeout="2s",
                load_assignment=dict(cluster_name=name, endpoints=[dict(lb_endpoints=[endpoint])]))


def envoy_config():
    sink = cluster("kedify_metrics_service", "keda-add-ons-http-interceptor-kedify-proxy-metric-sink.keda", 9901)
    sink["typed_extension_protocol_options"] = {"envoy.extensions.upstreams.http.v3.HttpProtocolOptions": {
        "@type": "type.googleapis.com/envoy.extensions.upstreams.http.v3.HttpProtocolOptions",
        "explicit_http_config": {"http2_protocol_options": {}}}}
    hosts, clusters = [], [sink]
    for case in ["rate", "concurrent", "floor", "comparison"]:
        name = PREFIX + "envoy-" + case
        hosts.append(dict(name=name, domains=[name + ".test"], routes=[
            dict(match=dict(prefix="/"), route=dict(cluster=name, timeout="55s"))]))
        clusters.append(cluster(name, name + "." + NS + ".svc", 8080))
    return Template((HERE / "envoy.yaml").read_text()).substitute(hosts=json.dumps(hosts), clusters=json.dumps(clusters))


def worker(kind, case, comparison_metric="concurrency", http_only=False):
    name = PREFIX + kind + "-" + case
    mode = "requestRate" if case in ("rate", "floor", "cold") else "concurrency"
    threshold = {"rate": "4", "concurrent": "3", "floor": "100", "cold": "100", "comparison": "3"}[case]
    if case == "comparison" and comparison_metric == "requestRate":
        mode, threshold = "requestRate", "4"
    if http_only and kind == "http" and case == "concurrent":
        threshold = "4"
    meta = dict(scalingMetric=mode, targetValue=threshold)
    if mode == "requestRate":
        meta.update(window="12s", granularity="1s")
    if kind == "http":
        meta.update(hosts=name + ".test", service=name, port="8080", trafficAutowire="false")
    else:
        meta["externalProxyMetricKey"] = name
    triggers = [dict(type="kedify-http" if kind == "http" else "kedify-envoy-http",
                     metricType="AverageValue", metadata=meta)]
    if case in ("concurrent", "comparison") and not http_only:
        triggers.append(dict(type="cpu", metricType="Utilization", metadata=dict(value="85")))
    low = 0 if case == "cold" else 2 if case == "floor" else 1
    high = 4 if case in ("floor", "comparison") else 2
    owner = resource("keda.sh/v1alpha1", "ScaledObject", name, spec=dict(scaleTargetRef=dict(name=name),
                     minReplicaCount=low, maxReplicaCount=high, pollingInterval=5, cooldownPeriod=10,
                     advanced=dict(horizontalPodAutoscalerConfig=dict(behavior=dict(
                         scaleDown=dict(stabilizationWindowSeconds=0)))), triggers=triggers))
    owner["metadata"]["annotations"] = ({"insights.kedify.io/ready-within-seconds": "5",
                                         "insights.kedify.io/max-extra-idle-seconds": "90"} if case == "cold" else
                                        {"insights.kedify.io/max-safe-replicas": "4"})
    container = dict(name="worker", image=PYTHON, command=["python", "/fixture/worker.py"],
                     env=[dict(name="WORKLOAD", value=name), dict(name="READY_AFTER", value="18" if case == "cold" else "0")],
                     readinessProbe=dict(httpGet=dict(path="/ready", port=8080), periodSeconds=2, failureThreshold=1),
                     resources=dict(requests=dict(cpu="100m" if case in ("concurrent", "comparison") else "15m", memory="24Mi"),
                                    limits=dict(cpu="160m", memory="64Mi")))
    # Start below a floor of two so the real HPA acquires the replicas field.
    return [service(name), deployment(name, min(low, 1), container), owner]


def manifests(comparison, load, seconds, comparison_metric, http_only=False):
    if load:
        name = NS + ("-compare-load" if comparison else "-load")
        args = ["python", "-u", "/fixture/load.py", "--seconds", str(seconds)]
        if comparison:
            args.append("--comparison")
        spec = pod(dict(name="requests", image=PYTHON, command=args,
                        resources=dict(requests=dict(cpu="25m", memory="24Mi"), limits=dict(cpu="250m", memory="64Mi"))))
        spec["restartPolicy"] = "Never"
        return [resource("batch/v1", "Job", name, spec=dict(backoffLimit=0, activeDeadlineSeconds=seconds+90,
                         template=dict(metadata=dict(labels={"app": name}), spec=spec)))]
    items = []
    if not comparison:
        items = [dict(apiVersion="v1", kind="Namespace", metadata=dict(name=NS, labels={"insights.kedify.io/scrape":"true"})),
                 resource("v1", "ConfigMap", NS, data={"worker.py": (HERE / "worker.py").read_text(),
                          "load.py": (HERE / "load.py").read_text(), "envoy.yaml": envoy_config()}),
                 resource("v1", "Service", NS + "-meter", spec=dict(selector={"app": NS + "-load"},
                          ports=[dict(name="http", port=8081, targetPort=8081)])),
                 service(PROXY), deployment(PROXY, 1, dict(name="envoy", image="envoyproxy/envoy:v1.33.0@sha256:56da5afd7df364350ff92de4fb49a9b09957c17295f2899f0a31cd12c28770c2",
                          args=["-c", "/fixture/envoy.yaml", "--concurrency", "1", "--log-level", "warn"],
                          resources=dict(requests=dict(cpu="25m", memory="40Mi"), limits=dict(cpu="250m", memory="100Mi"))))]
    for kind in ("http", "envoy"):
        cases = ["comparison"] if comparison else ["rate", "concurrent", "floor"]
        if kind == "http" and not comparison:
            cases.append("cold")
        for case in cases:
            items.extend(worker(kind, case, comparison_metric, http_only))
    return items


def corroborated_rates():
    owners = []
    for kind in ("http", "envoy"):
        owner = worker(kind, "rate")[-1]
        name = owner["metadata"]["name"]
        owner["spec"]["triggers"].append(dict(type="metrics-api", metricType="AverageValue", metadata=dict(
            url=f"http://{NS}-meter.{NS}.svc:8081/rate/{name}", valueLocation="rate", targetValue="4")))
        owners.append(owner)
    return owners


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", action="store_true")
    parser.add_argument("--comparison-metric", choices=["concurrency", "requestRate"],
                        help="Set the HTTP target mode on the two comparison owners.")
    parser.add_argument("--load", action="store_true")
    parser.add_argument("--corroborate", action="store_true", help="Add measured successful throughput to the two rate owners.")
    parser.add_argument("--seconds", type=int, default=1800, choices=range(60, 3601), metavar="60-3600")
    parser.add_argument("--http-only", action="store_true", help="omit companion CPU triggers from the generated workload owners")
    args = parser.parse_args()
    if args.http_only and (args.load or args.corroborate):
        parser.error("--http-only applies to workload owners")
    if args.corroborate and (args.load or args.comparison):
        parser.error("--corroborate emits only the two rate owners")
    if args.comparison_metric and (not args.comparison or args.load):
        parser.error("--comparison-metric applies to comparison owners")
    items = corroborated_rates() if args.corroborate else manifests(
        args.comparison, args.load, args.seconds, args.comparison_metric or "concurrency", args.http_only)
    print(json.dumps(dict(apiVersion="v1", kind="List", items=items)))
