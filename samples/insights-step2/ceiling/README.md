# Replica ceiling review

The synthetic fixtures use their own namespace on the dedicated AKS lab. Two workers target an external HTTP metric and CPU utilization respectively. A third receives the same external demand and has no approved capacity ceiling. All three start with a maximum of two replicas. A one-hour load generator cycles external demand through 35, 37 and 38 units and cycles the CPU request interval through 109, 98 and 89 milliseconds in one-minute steps. Each CPU request consumes about 12 milliseconds of CPU time.

Set the lab kubeconfig, verify its context and create the controls. Run each KEDR observation concurrently so they see the same demand.

```sh
kubectl config current-context
python3 fixture.py | kubectl --context kedify-rightsizing-lab create -f -
kedr scaling insights-step2-external --context kedify-rightsizing-lab -n insights-step2-ceiling --observe 7m --interval 6s
kedr scaling insights-step2-cpu --context kedify-rightsizing-lab -n insights-step2-ceiling --observe 7m --interval 6s
kedr scaling insights-step2-control --context kedify-rightsizing-lab -n insights-step2-ceiling --observe 7m --interval 6s
```

The external target is 10 units per worker. The CPU target is 50% of a 100m request. Both owners declare `insights.kedify.io/max-safe-replicas: "4"`. This annotation records the highest replica count the workload owner approves for downstream capacity and cost. It is an input to advisory review.

For an independent comparison at four external workers and three CPU workers, create the independent comparison workloads. The controls retain their original bounds. The load generator sends the same total CPU traffic to each CPU service.

```sh
python3 fixture.py --reviewed | kubectl --context kedify-rightsizing-lab create -f -
kubectl --context kedify-rightsizing-lab -n insights-step2-ceiling get hpa
```

The five-minute decision window requires an owned, healthy HPA continuously reporting a current maximum constraint with all workers ready. Readings must move both up and down and support one count within the declared ceiling. Unknown demand, an ambiguous rounded external reading and uncertain CPU coverage lead to review. Both external query fixtures hold on the unknown meaning of the field. Omission of the optional limit alone permits a measured proposal. The fixtures need the existing Kubernetes resource-metrics service for CPU. They add no RBAC.

### AKS observations on the earlier policy

On the dedicated AKS lab with Kubernetes 1.36.5 and KEDA v2.21.0-3, the saved five-minute external window showed 17.5–19 units per worker against a target of 10. The recommended ceiling was four. At the same total demand the independent comparison had four ready workers, with an HPA reading of 9.25 units per worker at the spot check.

The saved CPU window showed 58–69% at two ready workers against a target of 50% of a 100m request. The recommended ceiling was three. The comparison had three ready workers at 43% at the same spot check. Both comparison HPAs reported `DesiredWithinRange`. An earlier CPU run held while successive metric readings were indistinguishable for more than 90 seconds. The external control without an approved budget also held. The managed Dashboard preserved the three decisions across reload and read-only report export.

The external case uses the default generated HPA behavior. To tear down all ceiling fixtures after review, delete the dedicated namespace with `kubectl --context kedify-rightsizing-lab delete namespace insights-step2-ceiling`.
