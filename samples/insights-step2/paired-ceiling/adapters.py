"""Generate optional real Kafka and OTel scaler fixtures for the paired-ceiling lab."""
import argparse
import json

from fixture import IMAGE, NS as SIGNAL_NAMESPACE, SIGNAL, forecast

NS = "insights-step2-pair-adapters"
BROKER = "insights-step2-pair-broker"
OTEL = "insights-step2-pair-otel-source"
TOPIC = "insights-step2-pair-test"


def resource(api, kind, name, spec):
    return dict(apiVersion=api, kind=kind, metadata=dict(namespace=NS, name=name), spec=spec)


def deployment(name, image, *, cpu="100m", memory="64Mi", service_account=False, **settings):
    labels = dict(app=name)
    container = dict(name="worker", image=image, resources=dict(
        requests=dict(cpu="30m", memory="48Mi"), limits=dict(cpu=cpu, memory=memory)), **settings)
    template = dict(metadata=dict(labels=labels), spec=dict(
        automountServiceAccountToken=service_account, containers=[container]))
    return resource("apps/v1", "Deployment", name, dict(
        replicas=1, selector=dict(matchLabels=labels), template=template))


def service(name, ports):
    return resource("v1", "Service", name, dict(selector=dict(app=name),
                    ports=[dict(name=f"port-{n}", port=n, targetPort=n) for n in ports]))


def fixtures():
    broker_host = f"{BROKER}.{NS}.svc:9092"
    resources = [
        dict(apiVersion="v1", kind="Namespace",
             metadata=dict(name=NS, labels={"insights.kedify.io/scrape": "true"})),
        deployment(BROKER, "docker.redpanda.com/redpandadata/redpanda:v24.3.15", cpu="500m", memory="850Mi",
                   args=["redpanda", "start", "--mode", "dev-container", "--smp", "1", "--memory", "420M",
                         "--reserve-memory", "0M", "--kafka-addr", "0.0.0.0:9092", "--advertise-kafka-addr", broker_host]),
        service(BROKER, [9092]),
        deployment(OTEL, "ghcr.io/kedify/otel-add-on:v0.1.4", service_account=True,
                   env=[dict(name="KEDA_EXTERNAL_SCALER_PORT", value="4318")]),
        service(OTEL, [4317, 4318]),
    ]
    for kind in ["kafka", "kedify-kafka", "kedify-otel"]:
        name = "insights-step2-pair-" + kind
        if kind == "kedify-otel":
            settings = dict(scalerAddress=f"{OTEL}.{NS}.svc:4318", metricQuery="insights_step2_items", targetValue="10")
        else:
            settings = dict(bootstrapServers=broker_host, consumerGroup=name, topic=TOPIC,
                            lagThreshold="10", offsetResetPolicy="earliest")
        owner = resource("keda.sh/v1alpha1", "ScaledObject", name, dict(
            scaleTargetRef=dict(name=name), minReplicaCount=1, maxReplicaCount=2, pollingInterval=5,
            triggers=[forecast(), dict(type=kind, metricType="AverageValue", metadata=settings)]))
        owner["metadata"]["annotations"] = {"insights.kedify.io/max-safe-replicas": "4"}
        resources.extend([deployment(name, IMAGE, command=["python", "-m", "http.server", "8080"]), owner])
    return resources


def cpu_pairs():
    """Exercise an external HPA winner with a warm CPU competitor and a forecast-only hold."""
    resources = []
    for suffix, budget, percent in [("mixed", 4, 62), ("mixed-budget", 3, 62), ("forecast-cpu", 4, 52)]:
        name = "insights-step2-pair-" + suffix
        worker = deployment(name, IMAGE, cpu="120m", command=["python", "-c", f"""
import time
end = time.monotonic() + 1800
while time.monotonic() < end:
    start = time.monotonic()
    stop = time.process_time() + {percent / 10000:.5f}
    while time.process_time() < stop:
        pass
    time.sleep(max(0, .1 - (time.monotonic() - start)))
time.sleep(86400)
"""])
        worker["spec"]["template"]["spec"]["containers"][0]["resources"]["requests"]["cpu"] = "100m"
        signal = forecast() if suffix == "forecast-cpu" else dict(type="metrics-api", metricType="AverageValue",
            metadata=dict(valueLocation="depth", targetValue="10", url=f"http://{SIGNAL}.{SIGNAL_NAMESPACE}.svc:8080/demand"))
        if suffix == "forecast-cpu":
            signal["metadata"]["targetValue"] = "15"
        cpu = dict(type="cpu", metricType="Utilization", metadata=dict(value="50"))
        owner = resource("keda.sh/v1alpha1", "ScaledObject", name, dict(
            scaleTargetRef=dict(name=name), minReplicaCount=1, maxReplicaCount=2, triggers=[signal, cpu]))
        owner["metadata"]["annotations"] = {"insights.kedify.io/max-safe-replicas": str(budget)}
        resources.extend([worker, owner])
    return resources


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed-cpu", action="store_true", help="emit only the additional CPU comparison owners")
    args = parser.parse_args()
    print(json.dumps(dict(apiVersion="v1", kind="List", items=cpu_pairs() if args.mixed_cpu else fixtures())))
