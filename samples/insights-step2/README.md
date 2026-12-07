# ScaledObject configuration findings

The [two-trigger cooldown experiment](cooldown/README.md) exercises the same ScaledObject rule with Redis and an HTTP metrics trigger. Both use controller activity and worker readiness. The [replica ceiling experiment](ceiling/README.md) exercises numeric external and CPU ceilings and a missing-budget hold. The [multi-trigger experiment](driver/README.md) shows when the generated HPA selects the queue, when it selects CPU and when a missing reading makes attribution uncertain. Replica minimum findings identify repeated HPA constraints for review.

## Redis queue activation extension


This synthetic Redis fixture runs in the dedicated `kedify-rightsizing-lab` AKS context, in namespace `insights-step2`. One Deployment consumes each queue. The worker claims an item then sleeps for 15 seconds. The counter measures claims. Completion time is unknown.

The worker starts at zero replicas. Its explicit wait objective is 30 seconds. KEDA polls every 5 seconds and activates when the raw list length exceeds one. After activation its HPA targets two waiting items per replica, with a maximum of two replicas. KEDA cooldown is 30 seconds. The HPA uses the cluster's stabilization settings.

## Run

Set `KUBECONFIG` to the lab kubeconfig, confirm its current context and create the scoped manifests. The role binds read access to the worker's external metric for the existing Agent service account. The separate control metric deliberately has no grant. All other permissions come from the lab's existing Agent installation.

```sh
kubectl config current-context
kubectl --context kedify-rightsizing-lab create -f manifest.yaml -f control.yaml -f metrics-reader.yaml
```

With the Step 2 KEDR build, start the live observation first. In a separate terminal, run the load driver. Give the readers at least one cold observation before submitting work.

```sh
kedr scaling insights-step2-worker -n insights-step2 --context kedify-rightsizing-lab --observe=12m --interval=5s --json
python3 run-bursts.py
```

Each of three episodes begins with an empty queue, zero replicas and an inactive scaler. The driver enqueues one item, observes it for at least 60 seconds, adds three more items and waits for four claims and a cold reset. Review the raw backlog, readiness and source times together. The bounded proposal lowers `spec.triggers[0].metadata.activationListLength` from `1` to `0` only after two qualifying episodes. More singleton arrivals can then start workers. The scenario leaves the running ScaledObject at the original threshold.

For managed review, use the Step 2 Agent, API and Dashboard builds. Collect at sufficient cadence to see the missed objective and the wake. At a coarser cadence, the review reports missing evidence. The hourly evaluator saves the proposal and control investigation for the workload table, per-setting review and JSON export. The control must report the unavailable raw reading even if the HPA still has status. A cluster-admin KEDR run has different permissions from the Agent.

The Datadog cold-burst control compared one 20-item burst at each scaling target. Its last-claim windows were 143.5–156.6 seconds at target 2 and 287.47–300.86 seconds at target 20. Those runs motivate collecting demand and drain across repeated starts. They do not determine a new scaling target. [AKS findings](https://github.com/kedify/agent/issues/725) · [Step 2 acceptance and verification](https://github.com/kedify/dashboard-api-service/issues/73).

## AKS observations

On the original fixture, the managed evaluation observed a singleton waiting at least 51 seconds in three cold starts. Live KEDR measured at least 55 seconds over the same bursts. Both proposed lowering `spec.triggers[0].metadata.activationListLength` from 1 to 0. The sibling queue held because its raw metric read was denied. An independent validation worker at threshold 0 claimed a single item within 4.5, 2.6 and 3.9 seconds in three cold starts.

The feature Agent collector read AKS using the lab Agent identity and sent its observations through a local Proxy and Mimir. The managed hourly task ran on a shortened test schedule and saved both outcomes to PostgreSQL. Reloading the isolated Dashboard workload table and exporting JSON returned the saved proposal and investigation. Expanding two settings made two detail requests. These observations cover the feature builds and the read-only review path.

The [two-trigger ceiling experiment](paired-ceiling/README.md) compares a measured queue with a forecast and exercises both Kedify HTTP scalers.

The [HTTP traffic experiment](http-traffic/README.md) exercises the two Kedify HTTP scalers with live requests, measured completions, readiness failures and replica limits.

The [ready-demand experiment](ready-demand/README.md) compares RabbitMQ ready depth and an identified Prometheus total with two ambiguous signals. Older query fixtures with generated depth or OTLP gauges simulate demand. On the measured-demand policy they need a verified source contract for a numeric ceiling. When testing the HTTP completion-rate comparison, confirm the served workload and the per-worker requests/second target, then annotate the metrics-api trigger with `insights.kedify.io/demand-1: "<current ScaledObject generation>:work-per-second"`.
