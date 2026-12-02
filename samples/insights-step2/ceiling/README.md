# Replica ceiling review

The synthetic fixtures use their own namespace on the dedicated AKS lab. Two workers target an external HTTP metric and CPU utilization respectively. A third receives the same external demand and has no approved capacity ceiling. All three start with a maximum of two replicas. A one-hour load generator cycles external demand through 35, 37 and 38 units and alternates CPU request intervals between 108 and 92 milliseconds every 30 seconds. Each CPU request consumes about 12 milliseconds of CPU time.

Set the lab kubeconfig, verify its context and create the controls. Run each KEDR observation concurrently so they see the same demand.

```sh
kubectl config current-context
python3 fixture.py | kubectl --context kedify-rightsizing-lab create -f -
kedr scaling insights-step2-external --context kedify-rightsizing-lab -n insights-step2-ceiling --observe 7m --interval 6s
kedr scaling insights-step2-cpu --context kedify-rightsizing-lab -n insights-step2-ceiling --observe 7m --interval 6s
kedr scaling insights-step2-control --context kedify-rightsizing-lab -n insights-step2-ceiling --observe 7m --interval 6s
```

The external target is 10 units per worker. The CPU target is 50% of a 100m request. Both owners declare `insights.kedify.io/max-safe-replicas: "4"`. This annotation records the highest replica count the workload owner approves for downstream capacity and cost. It is an input to advisory review.

When the observations support four external workers and three CPU workers, create the independent comparison workloads. The controls retain their original bounds. The load generator sends the same total CPU traffic to each CPU service.

```sh
python3 fixture.py --reviewed | kubectl --context kedify-rightsizing-lab create -f -
kubectl --context kedify-rightsizing-lab -n insights-step2-ceiling get hpa
```

The five-minute decision window requires an owned, healthy HPA continuously reporting a current maximum constraint with all workers ready. Changing HPA readings must support one count within the declared ceiling. Unknown demand, an ambiguous rounded external reading and uncertain CPU coverage lead to review. The control demonstrates the hold for missing cost and capacity approval. The fixtures need the existing Kubernetes resource-metrics service for CPU. They add no RBAC.
