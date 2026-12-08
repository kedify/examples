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

With the queue empty the worker can scale to zero. Add twenty items, observe activation, and follow the HPA toward its ceiling of two. Each replica pops one item and spends 15 seconds on it. Redis reports the waiting list length, excluding items already claimed. Record the ScaledObject, the HPA owner reference, current and desired replicas, external metric and conditions at the same time. The owner defines a target of two waiting items per replica. Its polling interval governs activation from zero. The HPA controls the active replica count.

```sh
k exec deploy/sizing-queue -- redis-cli RPUSH sizing-items 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20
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

## Second pass with batch ownership

After the continuous consumer test, enable the optional ScaledJob. Both experiments can run on the same broker. The ScaledJob consumes its own list, creates up to two concurrent Jobs and models 15 seconds of work per item. A successful Job consumed exactly one item. If another consumer removed the item before claim, the Job fails and its exit state remains available for diagnosis.

```sh
k apply --dry-run=server -k batch
k apply -k batch
k exec deploy/sizing-queue -- redis-cli RPUSH sizing-jobs a b c d
k get jobs -l scaledjob.keda.sh/name=sizing-queue-job -w
k get jobs -l scaledjob.keda.sh/name=sizing-queue-job -o yaml
```

Record job ownership, creation and completion times, concurrency and outcomes. Compare the worker Deployment's generated HPA with the ScaledJob's directly owned Jobs. For queue checks under either model, compare Redis `LLEN` with the external metric and its timestamp. A generated HPA reports *per-replica* external utilization for `AverageValue`. Validate its range and denominator around activation before presenting it as waiting items. KEDA's external metric endpoint for the Deployment returns total queue length.

```sh
k get --raw '/apis/external.metrics.k8s.io/v1beta1/namespaces/rightsizing-followup/s0-redis-sizing-items?labelSelector=scaledobject.keda.sh%2Fname%3Dsizing-queue-worker'
k delete -k batch
```

## Compare two queue targets

After the first 20-item burst has drained and the Deployment has returned to zero, change only `listLength` on the fixture's ScaledObject. Use the same items, work time, floor and cap for both arms. Record the generated HPA before each burst. Prior higher replica recommendations may survive a brief idle period in the HPA stabilization window. Record `AbleToScale.reason`, `ScalingLimited.reason` and every target alongside the observations, or allow the window to expire before comparing steady-state outcomes.

For a cold comparison, keep the list empty and the worker at zero Pods for longer than the effective HPA downscale stabilization window before each burst. Hold the target fixed until the list drains and the worker returns to zero. Timestamp the enqueue and sample Redis `LLEN`, the HPA target and status, and desired and ready workers every 10–15 seconds. The last positive and first zero queue reads bracket the time the final item was claimed. Processing continues after the claim.

```sh
k patch scaledobject sizing-queue-worker --type=json -p '[{"op":"test","path":"/spec/triggers/0/metadata/listLength","value":"2"},{"op":"replace","path":"/spec/triggers/0/metadata/listLength","value":"20"}]'
k get hpa keda-hpa-sizing-queue-worker -o yaml
k exec deploy/sizing-queue -- redis-cli RPUSH sizing-items 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20
```

To return to the original target without changing the memory experiment, reverse the two values in the ScaledObject patch. The generated HPA follows its owner.
