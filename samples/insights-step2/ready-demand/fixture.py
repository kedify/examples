"""Print the isolated RabbitMQ and Prometheus ceiling fixtures as a Kubernetes List."""
import argparse
import json
import secrets
from pathlib import Path

NS = "insights-step2-ready-demand"
BROKER = "insights-step2-broker"
AUTH = "insights-step2-broker-auth"
PROM = "insights-step2-prom"
EXPORTER = "insights-step2-queue-metrics"
PYTHON = "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
RABBIT = "rabbitmq:4-management-alpine@sha256:74a59d9520d8b80f11871ba942e8a63645050b6500b5b74c22475c91ac4ad089"
PROMETHEUS = "prom/prometheus:v3.10.0@sha256:4a61322ac1103a0e3aea2a61ef1718422a48fa046441f299d71e660a3bc71ae9"


def resource(api, kind, name, **fields):
    return dict(apiVersion=api, kind=kind, metadata=dict(namespace=NS, name=name), **fields)


def secret_ref(name, key):
    return dict(name=name, valueFrom=dict(secretKeyRef=dict(name=AUTH, key=key)))


def deployment(name, image, *, volumes=None, **options):
    labels = dict(app=name)
    pod = dict(automountServiceAccountToken=False, containers=[dict(name="worker", image=image, **options)])
    if volumes:
        pod["volumes"] = volumes
    return resource("apps/v1", "Deployment", name, spec=dict(
        replicas=1, selector=dict(matchLabels=labels), template=dict(metadata=dict(labels=labels), spec=pod)))


def service(name, ports):
    return resource("v1", "Service", name, spec=dict(selector=dict(app=name),
                    ports=[dict(name=f"port-{n}", port=n) for n in ports]))


def client(name, role, queue=""):
    env = [secret_ref("LOGIN", "username"), secret_ref("PASS", "password"), secret_ref("BROKER_HTTP", "url"),
           dict(name="ROLE", value=role), dict(name="QUEUE", value=queue)]
    return deployment(name, PYTHON, env=env, command=["/bin/sh", "-ec"],
                      args=["pip install -q --disable-pip-version-check pika==1.3.2 && exec python /src/client.py"],
                      volumes=[dict(name="src", configMap=dict(name="insights-step2-client"))],
                      volumeMounts=[dict(name="src", mountPath="/src")],
                      resources=dict(requests=dict(cpu="10m", memory="20Mi")))


def publisher():
    name = "insights-step2-publisher"
    pod = client(name, "publish")["spec"]["template"]
    pod["spec"]["restartPolicy"] = "Never"
    return resource("batch/v1", "Job", name, spec=dict(backoffLimit=1, template=pod))


def fixtures():
    config = f'global:\n  scrape_interval: 5s\nscrape_configs:\n- job_name: queue\n  static_configs:\n  - targets: ["{EXPORTER}:8080"]\n'
    items = [
        resource("v1", "ConfigMap", "insights-step2-client", data={"client.py": Path(__file__).with_name("client.py").read_text()}),
        deployment(BROKER, RABBIT, env=[secret_ref("RABBITMQ_DEFAULT_USER", "username"), secret_ref("RABBITMQ_DEFAULT_PASS", "password")],
                   readinessProbe=dict(tcpSocket=dict(port=15672), periodSeconds=4), resources=dict(requests=dict(cpu="100m", memory="256Mi"))),
        service(BROKER, [5672, 15672]), publisher(),
        client(EXPORTER, "export"), service(EXPORTER, [8080]),
        resource("v1", "ConfigMap", PROM, data={"prometheus.yml": config}),
        deployment(PROM, PROMETHEUS, args=["--config.file=/cfg/prometheus.yml", "--storage.tsdb.path=/prometheus",
                   "--storage.tsdb.retention.time=1h"], volumes=[dict(name="cfg", configMap=dict(name=PROM))],
                   volumeMounts=[dict(name="cfg", mountPath="/cfg")]), service(PROM, [9090]),
    ]
    for queue in ("ready", "mixed", "promready", "promhold"):
        name = "insights-step2-" + queue
        if queue in ("ready", "mixed"):
            metadata = dict(protocol="http", hostFromEnv="BROKER_HTTP", queueName=queue, mode="QueueLength", value="10")
            if queue == "ready":
                metadata["excludeUnacknowledged"] = "true"
            trigger = dict(type="rabbitmq", metadata=metadata)
        else:
            metric = "step2_ready_items" if queue == "promready" else "step2_test_percentage"
            trigger = dict(type="prometheus", metadata=dict(query=metric, threshold="10" if queue == "promready" else "30", ignoreNullValues="false",
                           serverAddress=f"http://{PROM}.{NS}.svc:9090"))
        owner = resource("keda.sh/v1alpha1", "ScaledObject", name, spec=dict(scaleTargetRef=dict(name=name),
                         minReplicaCount=1, maxReplicaCount=2, triggers=[trigger]))
        annotations = {"insights.kedify.io/max-safe-replicas": "3"}
        if queue != "promhold":
            annotations["insights.kedify.io/demand-0"] = "1:ready-items"
        owner["metadata"]["annotations"] = annotations
        items.extend([client(name, "consume", queue), owner])
    return dict(apiVersion="v1", kind="List", items=items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret", action="store_true", help="generate credentials once for a fresh lab namespace")
    args = parser.parse_args()
    if args.secret:
        password = secrets.token_hex(18)
        print(json.dumps(resource("v1", "Secret", AUTH, stringData=dict(
            username="lab", password=password, url=f"http://lab:{password}@{BROKER}.{NS}.svc:15672/"))))
    else:
        print(json.dumps(fixtures()))
