# GPU and JVM guidance fixtures

## Live JVM

Apply `jvm.yaml`, then `prometheus.yaml`, to the intended lab context. The fixture runs Java 21 with `-Xms64m -Xmx128m`, an 8 MiB direct buffer and a 256 MiB container limit. Its configured Hotspot exporter serves application metrics. The process reads its cgroup v2 usage, finite limit and working set (usage minus inactive file cache). The fixture selects Serial GC explicitly. The GC rule requires fresh pause counters from both Copy and MarkSweepCompact. Export the ConfigMap’s `rules.yml` alongside `jvm-rules-test.yaml` and run `promtool test rules jvm-rules-test.yaml` to exercise a missing collector. The namespace-scoped Prometheus evaluates nine normalization rules every ten seconds and retains two hours locally.

After twenty minutes, run KEDR with `--namespace insights-step6-jvm --runtime-guidance` and the scoped Prometheus service URL. Review the JVM row and its runtime sources. The first five minutes of each container lifetime are excluded from steady-state guidance. The effective heap ceiling can differ from the JVM argument. To exercise connected collection, configure the Agent's federation service as `insights-step6-jvm/insights-step6-prometheus:9090`. Remove the dedicated namespace when finished.

## Java 21 G1 and startup failure

Render this isolated CPU-only fixture using Python 3 and PyYAML. It reuses the Serial fixture’s Java source, simpleclient 0.16.0, pinned images and scoped Prometheus Role. The three Deployments run the same exporter main class in a 256 MiB cgroup. The healthy case uses `-Xms64m -Xmx128m`. The mismatch case uses `-Xms64m -Xmx512m` with a small live heap. The startup case uses `-Xms128m -Xmx64m` and exits during HotSpot initialization before the exporter listens. Kubernetes reports repeated exit 1 and the target stays down. This is a startup configuration review; these exits provide no OOM diagnosis.

```sh
python3 jvm_g1.py > /tmp/insights-step6-jvm-g1.yaml
kubectl --context "$LAB_CONTEXT" apply -f /tmp/insights-step6-jvm-g1.yaml
kubectl --context "$LAB_CONTEXT" -n insights-step6-jvm-g1 port-forward svc/insights-step6-prometheus 19846:9090
```

In another shell, run the read-only check after the three workloads have started and Prometheus has at least four minutes of data. It reports current owner identities, startup history, both effective ceilings, and cumulative pause counts and seconds per bean. The check requires at least one measured pause. The optional log comparison matches counts and durations against bounded GC logs, retrying across scrape races. A full GC or concurrent-mark cycle may legitimately be absent in a short run. Allow at least 20 additional minutes of uninterrupted measurements for steady-state runtime guidance. Scope KEDR to `--namespace insights-step6-jvm-g1 --runtime-guidance` and this Prometheus. The configured Agent federation Service is `insights-step6-jvm-g1/insights-step6-prometheus:9090`. Delete only this fixture namespace after both consumers finish.

```sh
python3 check_jvm_g1.py --context "$LAB_CONTEXT" --prometheus http://127.0.0.1:19846 --check-pauses
```

The pinned Temurin 21.0.13.1+2 HotSpot exposes three GC management beans. The exporter divides their accumulated collection milliseconds by 1000. Young evacuation and full collection pauses use `G1 Young Generation` and `G1 Old Generation`. On this exact build, `G1 Concurrent GC` measures only the VM’s Remark and Cleanup stop-the-world operations. Concurrent tracing and rebuild run outside that scope. Confirm the accounting before adapting this allowlist to another JVM. [HotSpot GC management](https://github.com/openjdk/jdk21u/blob/jdk-21.0.13.1%2B2/src/hotspot/share/gc/g1/g1MonitoringSupport.cpp#L374-L393) · [Pause VM operations](https://github.com/openjdk/jdk21u/blob/jdk-21.0.13.1%2B2/src/hotspot/share/gc/g1/g1VMOperations.cpp#L165-L195) · [Concurrent marking thread](https://github.com/openjdk/jdk21u/blob/jdk-21.0.13.1%2B2/src/hotspot/share/gc/g1/g1ConcurrentMarkThread.cpp#L229-L252) · [simpleclient unit conversion](https://github.com/prometheus/client_java/blob/parent-0.16.0/simpleclient_hotspot/src/main/java/io/prometheus/client/hotspot/GarbageCollectorExports.java#L50-L60)

The recording rule sums three four-minute rates in pause seconds per elapsed second. Each counter must be fresh within 30 seconds, have 22 of 24 scheduled scrapes and show zero resets. The rule also requires the verified exporter runtime version and a fresh process start time spanning the window. Raw metrics, target health, version and process start must match on scrape job, instance, namespace, container and Pod UID. Multiple discovered targets for one normalized identity withhold that identity’s measurements. Missing heap configuration or a collector stays missing. The rules share the Serial signal names and the source labels `jvm-exporter` and `cgroup`.

```sh
rules_dir=$(mktemp -d)
yq -r 'select(.kind == "ConfigMap" and .metadata.name == "insights-step6-prometheus").data."rules.yml"' /tmp/insights-step6-jvm-g1.yaml > "$rules_dir/rules.yml"
cp jvm-g1-rules-test.yaml "$rules_dir/"
(cd "$rules_dir" && promtool test rules jvm-g1-rules-test.yaml)
```

In the dedicated AKS mismatch workload, the GC log recorded one concurrent marking cycle lasting 8.738 ms. Its Remark and Cleanup pauses lasted 1.493 ms and 0.046 ms. The matching exporter bean reported two collections and 0.001 s total at millisecond precision. Four young pauses totaled 13.124 ms in the log and 0.013 s in the exporter. These were actual process measurements. Compare the raw counters in the check output with `kubectl logs deploy/insights-step6-jvm-g1-mismatch -c app` in the fixture namespace.

## GPU replay

Run `python3 gpu_kedr_replay.py /path/to/kedr` with the Step 6 KEDR build. This test serves synthetic Kubernetes inventory and Prometheus samples on loopback and runs the normal KEDR command. It needs no cluster, device or cloud spend. The control file models two exclusive A100-SXM4-80GB devices for one worker. One device is unused throughout, the worker completes ten requests per second, and the queue stays empty. The representative seven-day peak is twelve requests per second, and a qualified one-device trial sustains sixteen. The expected advisory is a two-to-one canary and 0.5 allocated GPU-hours in the measured interval.

Select a replay with `--case`. All cases use synthetic device samples and run
KEDR against loopback Kubernetes and Prometheus APIs.

| Case | Expected finding |
| --- | --- |
| `a100` (default) | Two A100-SXM4-80GB devices, same-profile one-device canary |
| `t4` | Two Tesla T4 devices, each with 15,360 MiB capacity, same-profile one-device canary |
| `t4-missing-history` | Held because the representative seven-day peak is missing |
| `amd-whole` | One whole AMD device, measured activity and VRAM, 0.25 GPU-hours, observation only |
| `amd-missing-total` | Held with no GPU-hours because total VRAM is missing |
| `amd-partition` | Held with no GPU-hours. The CPX partition leaves only allocation and exporter reachability |

`gpu-amd-exporter.prom` contains synthetic v1.5.1 AMD Device Metrics Exporter
samples for the `amd-whole` control. `gpu_gfx_activity` is a percentage.
`gpu_used_vram` and `gpu_total_vram` are MiB. Enable `POD_UUID` and `GPU_UUID`
in `GPUConfig.Labels`. In v1.5.1, the exporter starts its pod watcher only if
an `ExtraPodLabels` mapping is configured. An example in exporter ConfigMap JSON
is `"ExtraPodLabels": {"workload_app": "app.kubernetes.io/name"}` inside `GPUConfig`.
Grant the AMD exporter service account `list` and `watch` on pods across all
namespaces. The informer uses the cluster-wide pods endpoint with a
`spec.nodeName` filter, so a single-namespace Role is insufficient. Verify
`pod_uuid` on each attributed sample. The configured `workload_app` metric
label is visible to other scrape consumers. Kedify ignores it, and its source
application label may be absent from the pod.
[AMD v1.5.1 pod informer](https://github.com/ROCm/device-metrics-exporter/blob/v1.5.1/pkg/client/k8s.go#L473-L482)

The fixture carries both identities, the raw board identifier
in `card_model` and the bare-metal SPX/NPS1 partition labels. The normalized
rows use `amd-device-metrics` and the workload's `amd.com/gpu` allocation.
The Agent collects AMD device measurements through the configured trusted
`agent.insights.gpu.amdExistingService` endpoint. KEDR can consume normalized
AMD rows from a trusted Prometheus source selected with `--prometheus-url`. The shipped GPU rule group maps NVIDIA DCGM fields. For raw AMD gauges the Agent’s direct collector verifies Pod and whole-device identity before publishing observations.
Physical AMD GPU-hours require complete whole-device observations for every
allocated unit on every current worker. An allocation count or a reachable
exporter alone leaves GPU-hours unknown. The `amd-partition` replay supplies the
rows the Agent sends when the exporter reports CPX: `kubernetes/allocation`
and `amd-collector/node_reporting`. The control asserts that its Prometheus response contains a reporting sample for the fixture Pod and node. Managed Insights displays node coverage. KEDR holds the finding because the device observations are absent. To exercise
the raw exposition variant, change `gpu_compute_partition_type="spx"` to
`gpu_compute_partition_type="cpx"` on all three gauges.
The fixture supplies no exclusive-ownership or one-device trial attestation.
Validate the exposition with `promtool check metrics < gpu-amd-exporter.prom`.
[AMD exporter configuration](https://github.com/ROCm/device-metrics-exporter/blob/v1.5.1/docs/configuration/configmap.md)

Real clusters must supply attributable DCGM utilization, framebuffer use and capacity for each physical UUID, verified exclusive ownership, per-worker successful throughput and queue, a representative seven-day demand peak and a separately qualified same-revision one-device trial. See the [signal and canary contract](https://github.com/kedify/recommender/tree/271080b30504bc773419db68512aa95605e02efd/runtimeguidance). Missing inputs produce an observation or hold. The archived lab A100 retained roughly 28 GiB with 0% utilization. A model can stay resident between requests. That observation supplies no evidence that a smaller device can run the same workload.

The GPU replay exercises the live command against synthetic sources. The JVM fixture produces real process and cgroup measurements.

For whole NVIDIA GPU-hours, KEDR classifies the workload's live Kubernetes
resource specification and marks eligible allocation rows. The recording rules
leave this native-inventory marker to the reader.

The GPU recording rules normalize DCGM Exporter 4.9 default gauges from ratio to percent and bytes to MiB. The vLLM 0.10.2 throughput mapping counts stop and length completions, excluding aborted requests. Use one cluster per rule group. Run `promtool test rules gpu-rules-test.yaml` here to check unit conversion, unique device ownership and successful throughput. [NVIDIA counters](https://github.com/NVIDIA/dcgm-exporter/blob/4.9.0/etc/default-counters.csv) · [vLLM metrics](https://docs.vllm.ai/en/v0.10.2/design/metrics.html)
