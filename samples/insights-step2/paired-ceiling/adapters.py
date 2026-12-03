"""Generate optional real Kafka and OTel scaler fixtures for the paired-ceiling lab."""
import json

from fixture import IMAGE, forecast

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
        dict(apiVersion="v1", kind="Namespace", metadata=dict(name=NS)),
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


if __name__ == "__main__":
    print(json.dumps(dict(apiVersion="v1", kind="List", items=fixtures())))
