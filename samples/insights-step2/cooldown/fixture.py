"""Generate the isolated resources for the two-trigger cooldown experiment."""
import argparse
import json

NS = "insights-step2-cooldown"
HTTP = "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
REDIS = "redis:7.4-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe"


def resource(api, kind, name, **fields):
    return dict(apiVersion=api, kind=kind, metadata=dict(name=name, namespace=NS), **fields)


def deployment(name, containers, replicas, volumes=()):
    labels = {"app": name}
    return resource("apps/v1", "Deployment", name, spec=dict(
        replicas=replicas, selector=dict(matchLabels=labels), template=dict(
            metadata=dict(labels=labels), spec=dict(automountServiceAccountToken=False,
                terminationGracePeriodSeconds=1, volumes=list(volumes), containers=containers))))


def container(name, image, **fields):
    return dict(name=name, image=image, resources=dict(requests=dict(cpu="5m", memory="12Mi"),
                limits=dict(cpu="100m", memory="48Mi")), **fields)


parser = argparse.ArgumentParser(description=__doc__)
outputs = parser.add_mutually_exclusive_group()
outputs.add_argument("--floor", action="store_true", help="Emit the positive minimum review control.")
outputs.add_argument("--comparison", type=int, nargs=2, metavar=("REDIS_SECONDS", "HTTP_SECONDS"),
                    help="Emit only two independent workers at the reviewed cooldowns.")
args = parser.parse_args()
if args.comparison and any(seconds <= 10 or seconds > 50 for seconds in args.comparison):
    parser.error("comparison values must fit the declared 40-second extra idle budget")

signal = "insights-step2-signal"
share = [dict(name="signal", mountPath="/signal")]
items = [dict(apiVersion="v1", kind="Namespace", metadata=dict(name=NS, labels={"insights.kedify.io/scrape": "true"})),
         deployment(signal, [container("redis", REDIS, args=["redis-server", "--save", "", "--appendonly", "no"],
                    volumeMounts=share),
                    container("http", HTTP, volumeMounts=share, command=["sh", "-ec",
                        """echo '{"depth":0}' > /signal/depth; exec python -m http.server 8080 --directory /signal"""])],
                    1, [dict(name="signal", emptyDir={})]),
         resource("v1", "Service", signal, spec=dict(selector=dict(app=signal),
             ports=[dict(name="redis", port=6379), dict(name="http", port=8080)]))]
if args.comparison:
    items = []
for index, (kind, metadata) in enumerate((
    ("redis", dict(address=f"{signal}.{NS}.svc:6379", listName="pulse", listLength="1")),
    ("metrics-api", dict(url=f"http://{signal}.{NS}.svc:8080/depth", valueLocation="depth", targetValue="1")),
)):
    name = f"insights-step2-{kind}" + ("-reviewed" if args.comparison else "")
    worker = container("worker", REDIS, command=["sleep", "86400"], readinessProbe={
        "exec": {"command": ["true"]}, "initialDelaySeconds": 16, "periodSeconds": 1})
    owner = resource("keda.sh/v1alpha1", "ScaledObject", name, spec=dict(
        scaleTargetRef=dict(name=name), minReplicaCount=0, maxReplicaCount=2, pollingInterval=2,
        cooldownPeriod=args.comparison[index] if args.comparison else 10, triggers=[dict(type=kind, metadata=metadata)]))
    owner["metadata"]["annotations"] = {"insights.kedify.io/ready-within-seconds": "8",
                                       "insights.kedify.io/max-extra-idle-seconds": "40"}
    items.extend([deployment(name, [worker], 0), owner])
if args.floor:
    name = "insights-step2-floor"
    worker = container("worker", REDIS, command=["sleep", "86400"])
    floor = resource("keda.sh/v1alpha1", "ScaledObject", name, spec=dict(
        scaleTargetRef=dict(name=name), minReplicaCount=2, maxReplicaCount=6,
        advanced=dict(horizontalPodAutoscalerConfig=dict(behavior=dict(scaleDown=dict(stabilizationWindowSeconds=0)))),
        triggers=[dict(type="metrics-api", metadata=dict(
            url=f"http://{signal}.{NS}.svc:8080/depth", valueLocation="depth", targetValue="10"))]))
    items = [deployment(name, [worker], 2), floor]
print(json.dumps(dict(apiVersion="v1", kind="List", items=items)))
