# Queue scaling and repeatable OOM fixtures

Use these in an isolated test cluster with KEDA, a NetworkPolicy-capable CNI, an existing `rightsizing-followup` namespace, and KEDA installed in `keda`. The ClusterIP Redis instance contains in-memory synthetic data. Changing namespaces also requires updating the scaler address and the NetworkPolicy's KEDA namespace selector.

Choose your test context explicitly. On the shared AKS lab, verify the context and kube-system UID against the lab inventory before making changes. Check for existing `sizing-*` fixtures before using the commands.

```sh
k() { kubectl --context "$LAB_CONTEXT" -n rightsizing-followup "$@"; }
k apply --dry-run=server -k baseline
k apply -k baseline
k rollout status deployment/sizing-queue
k get scaledobject sizing-queue-worker
k get hpa keda-hpa-sizing-queue-worker -o yaml
```

With the queue empty the worker can scale to zero. Add ten items, observe activation, and follow the HPA toward its ceiling of two. Each replica pops one item and spends 15 seconds on it. Redis reports the waiting list length, excluding items already claimed. Record the ScaledObject, the HPA owner reference, current and desired replicas, external metric and conditions at the same time. The owner defines a target of two waiting items per replica. Its polling interval governs activation from zero. The HPA controls the active replica count.

```sh
k exec deploy/sizing-queue -- redis-cli RPUSH sizing-items 1 2 3 4 5 6 7 8 9 10
k exec deploy/sizing-queue -- redis-cli LLEN sizing-items
k get hpa keda-hpa-sizing-queue-worker -w
```

The separate memory Deployment touches 64 MiB after 20 seconds under a 48 MiB limit. Capture the old Pod's last termination reason and timestamp, restart count and memory request/limit before the old Pod disappears. Apply the paired test overlay to the fixture and observe a fresh Pod retain the same 64 MiB with a 100 MiB request and limit. This tests the outcome of an explicit operator experiment. A working profile does not establish an optimal setting or a production recommendation.

```sh
k get pod -l app=sizing-oom-pair -o yaml
k apply -k recovered
k rollout status deploy/sizing-oom-pair
k logs deploy/sizing-oom-pair
k top pod -l app=sizing-oom-pair --containers
```

Reapplying `baseline` starts a fresh OOM cycle. Remove only this fixture with `k delete -k baseline`. Existing CPU, memory, standalone HPA, CronJob and optional GPU workloads are described in [examples PR #129](https://github.com/kedify/examples/pull/129).
