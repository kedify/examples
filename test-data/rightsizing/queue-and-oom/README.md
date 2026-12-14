# Queue scaling and repeatable OOM fixtures

Use a disposable cluster with KEDA installed in `keda`, a NetworkPolicy-capable CNI and an empty `rightsizing-followup` namespace. The manifests and commands assume these exact namespace names. Redis runs behind a ClusterIP service and stores synthetic data in memory.

Set `LAB_CONTEXT` to the test context. Check for existing `sizing-*` resources before proceeding. Start at the repository root.

```sh
cd test-data/rightsizing/queue-and-oom
queue_kubectl() { kubectl --context "${LAB_CONTEXT:?set LAB_CONTEXT first}" -n rightsizing-followup "$@"; }
```

If collection requires namespace opt-in, label only your test namespace before collecting evidence.

```sh
kubectl --context "${LAB_CONTEXT:?set LAB_CONTEXT first}" label namespace rightsizing-followup insights.kedify.io/scrape=true
```

## Deployment and ScaledObject

The [Step 2 sample](https://github.com/kedify/examples/tree/main/samples/insights-step2/) uses an activation threshold of one. This comparison uses the default zero threshold and keeps both consumers on one NetworkPolicy-protected broker with separate lists. That lets you change the Deployment's queue target without changing the batch workload.

```sh
queue_kubectl apply --dry-run=server -k baseline
queue_kubectl apply -k baseline
queue_kubectl rollout status deployment/sizing-queue
queue_kubectl get scaledobject sizing-queue-worker
queue_kubectl get hpa keda-hpa-sizing-queue-worker -o yaml
```

With the queue empty the worker can scale to zero. Add twenty items, observe activation, and follow the HPA toward its ceiling of two. Each replica pops one item and spends 15 seconds on it. Redis reports the waiting list length, excluding items already claimed. Record the ScaledObject, the HPA owner reference, current and desired replicas, external metric and conditions at the same time. The owner defines a target of two waiting items per replica. Its polling interval governs activation from zero. The HPA controls the active replica count.

```sh
queue_kubectl exec deploy/sizing-queue -- redis-cli RPUSH sizing-items 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20
queue_kubectl exec deploy/sizing-queue -- redis-cli LLEN sizing-items
queue_kubectl get --raw '/apis/external.metrics.k8s.io/v1beta1/namespaces/rightsizing-followup/s0-redis-sizing-items?labelSelector=scaledobject.keda.sh%2Fname%3Dsizing-queue-worker'
queue_kubectl get hpa keda-hpa-sizing-queue-worker -w
```

Compare `LLEN sizing-items` with the timestamped external metric for this ScaledObject. The endpoint returns total queue length. The generated HPA reports a per-replica value for `AverageValue`. Check the replica count when comparing them. Stop the watch with Ctrl+C.

## Paired memory recovery

The separate memory Deployment touches 64 MiB after 20 seconds under a 48 MiB limit. Capture the old Pod's last termination reason and timestamp, restart count and memory request/limit before the old Pod disappears. Apply the paired test overlay to the fixture and observe a fresh Pod retain the same 64 MiB with a 100 MiB request and limit. This tests the outcome of an explicit operator experiment. A working profile does not establish an optimal setting or a production recommendation.

```sh
queue_kubectl get pod -l app=sizing-oom-pair -o yaml
queue_kubectl apply -k recovered
queue_kubectl rollout status deploy/sizing-oom-pair
queue_kubectl logs -f deploy/sizing-oom-pair
```

Rollout can finish during the initial sleep. Wait for `64 MiB retained`, then stop following logs with Ctrl+C. Wait for a fresh metrics sample from the new Pod before recording usage.

```sh
queue_kubectl top pod -l app=sizing-oom-pair --containers
```

Reapplying `baseline` starts a fresh OOM cycle. The [additional rightsizing workloads in PR #129](https://github.com/kedify/examples/pull/129) are separate and optional.

## Second pass with batch ownership

After the continuous consumer test, enable the optional ScaledJob. Both experiments can run on the same broker. The ScaledJob consumes its own list, creates up to two concurrent Jobs and models 15 seconds of work per item. A successful Job consumed exactly one item. If another consumer removed the item before claim, the Job fails and its exit state remains available for diagnosis.

```sh
queue_kubectl apply --dry-run=server -k batch
queue_kubectl apply -k batch
queue_kubectl exec deploy/sizing-queue -- redis-cli RPUSH sizing-jobs a b c d
queue_kubectl exec deploy/sizing-queue -- redis-cli LLEN sizing-jobs
queue_kubectl get jobs -l scaledjob.keda.sh/name=sizing-queue-job -w
# Stop the watch with Ctrl+C before inspecting Job details.
queue_kubectl get jobs -l scaledjob.keda.sh/name=sizing-queue-job -o yaml
```

Record job ownership, creation and completion times, concurrency and outcomes. Compare the worker Deployment's generated HPA with the ScaledJob's directly owned Jobs. Compare `LLEN sizing-jobs` with the number of active Jobs. KEDA does not expose a ScaledObject external metric for this ScaledJob.

A Job calls `LPOP` before it starts processing, so the list excludes work in progress. The default ScaledJob strategy also subtracts running Jobs. With one item waiting and one Job running, the next item can wait until that Job finishes, even below the concurrency cap.

## Compare two queue targets

After the first 20-item burst has drained and the Deployment has returned to zero, change only `listLength` on the fixture's ScaledObject. Use the same items, work time, floor and cap for both arms. Record the generated HPA before each burst. Prior higher replica recommendations may survive a brief idle period in the HPA stabilization window. Record `AbleToScale.reason`, `ScalingLimited.reason` and every target alongside the observations, or allow the window to expire before comparing steady-state outcomes.

For a cold comparison, keep the list empty and the worker at zero Pods for longer than the effective HPA downscale stabilization window before each burst. Hold the target fixed until the list drains and the worker returns to zero. Timestamp the enqueue and sample Redis `LLEN`, the HPA target and status, and desired and ready workers every 10–15 seconds. The last positive and first zero queue reads bracket the time the final item was claimed. Processing continues after the claim.

```sh
queue_kubectl patch scaledobject sizing-queue-worker --type=json -p '[{"op":"test","path":"/spec/triggers/0/metadata/listLength","value":"2"},{"op":"replace","path":"/spec/triggers/0/metadata/listLength","value":"20"}]'
queue_kubectl get hpa keda-hpa-sizing-queue-worker -o yaml
queue_kubectl exec deploy/sizing-queue -- redis-cli RPUSH sizing-items 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20
```

To return to the original target without changing the memory experiment, reverse the two values in the ScaledObject patch. The generated HPA follows its owner.

## Cleanup

If you installed the batch overlay, run `queue_kubectl delete -k batch` first. Remove the broker, worker and memory fixture with `queue_kubectl delete -k baseline`, even if you applied `recovered`. If you added the scrape label, remove it with `kubectl --context "${LAB_CONTEXT:?set LAB_CONTEXT first}" label namespace rightsizing-followup insights.kedify.io/scrape-`. Leave pre-existing labels and the namespace in place.
