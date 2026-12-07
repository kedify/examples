# Kedify HTTP scalers under traffic

The client sends real requests through the namespace's Kedify proxy and through a fixture Envoy that reports counters to the installed HTTP add-on. Each worker returns its workload name. The client counts a success only when it receives HTTP 200 and the expected name. Everything runs in `insights-step2-http-traffic`. The fixture creates no roles or role bindings.

| Workload suffix | Traffic and configuration | Review |
| --- | --- | --- |
| `http-rate`, `envoy-rate` | About 14–15 successful requests/s per workload, target 4, ceiling 2, approved ceiling 4 | Investigate sustained cap pressure with HTTP as the sole trigger. The additional metrics-api completion reading provides context. An opaque field cannot corroborate an HTTP winner. |
| `http-concurrent`, `envoy-concurrent` | Ten or eleven requests held for four seconds, target 3 in flight per worker, plus CPU | Identify the trigger the HPA selected. A quiet CPU reading cannot validate an HTTP-led increase. |
| `http-floor`, `envoy-floor` | One request/s, high target, two-replica minimum | Investigate the minimum. Lowering it requires an availability decision. An explicit scale-to-zero cooldown is redundant for either workload. |
| `http-cold` | Minimum zero, delayed readiness, returning requests | Inspect scale-to-zero, activation and subsequent readiness. A numeric cooldown requires two comparable cold returns and a third confirming one. The Envoy scaler requires a positive minimum. |

Set `KUBECONFIG` to the dedicated lab kubeconfig, verify the context, and run from this directory. The load Job runs for 30 minutes by default and accepts a duration from 60 through 3,600 seconds. The lab needs the Kedify KEDA distribution with its HTTP add-on, the standard proxy metrics sink and namespace proxy support.

```sh
kubectl config current-context
python3 fixture.py | kubectl --context kedify-rightsizing-lab apply -f -
python3 fixture.py --load | kubectl --context kedify-rightsizing-lab apply -f -
kubectl --context kedify-rightsizing-lab -n insights-step2-http-traffic logs -f job/insights-step2-http-traffic-load
```

Once both rate workloads have two ready replicas and their HPAs report `TooManyReplicas`, observe each workload. Repeat the command with `insights-step2-envoy-rate`. In Insights, reload the workload table, open Replica ceiling and compare the field, generation, proposal and evidence with live KEDR.

```sh
kedr scaling insights-step2-http-rate --context kedify-rightsizing-lab -n insights-step2-http-traffic --observe=7m --interval=8s --json
python3 fixture.py --corroborate | kubectl --context kedify-rightsizing-lab apply -f -
```

The second command updates only the two disposable rate ScaledObjects. The added `metrics-api` trigger reads the client's trailing 12-second successful completion rate, with the same target of 4 per replica. Wait for the new HPA readings and repeat the observation for each workload. A smaller approved budget, an unavailable reading or inconsistent demand should produce an investigation. In production, Insights can use an existing measured trigger. For HTTP alone, an operator can check application throughput separately. Adding a trigger changes autoscaling behavior and adds scaler polling. This lab's throughput endpoint stops with the finite Job.

For a concurrency comparison, `fixture.py --comparison` emits two sibling workloads with a maximum of four. `fixture.py --comparison --load --seconds 660` emits their finite load Job. Use `--comparison --comparison-metric requestRate` to repeat the held-request experiment with both targets set to 4 requests/s. To inspect readiness, create `/tmp/unready` in one floor worker's container for over two minutes, then remove it.

To reproduce a trigger error while the main load Job is serving the meter, replace the comparison owner's CPU trigger with a metrics trigger that receives a 404. Repeat for `insights-step2-envoy-comparison`. The resulting investigation should show the trigger error and unknown HPA selection.

```sh
kubectl --context kedify-rightsizing-lab -n insights-step2-http-traffic patch scaledobject insights-step2-http-comparison --type=json -p '[{"op":"replace","path":"/spec/triggers/1","value":{"type":"metrics-api","metricType":"AverageValue","metadata":{"url":"http://insights-step2-http-traffic-meter.insights-step2-http-traffic.svc:8081/missing","valueLocation":"rate","targetValue":"4"}}}]'
```

On KEDA `v2.21.0-3` with the HTTP add-on `v0.11.1-8` gRPC bridge enabled, each proxy counted 10 open requests and 2.6 requests/s while the HPA reported 6.5 units per worker at two replicas. A configured concurrency target does not establish that the published reading is pure concurrency. The Dashboard shows the HPA reading and configured target separately. Insights uses existing Agent reads. Proxy diagnostics and the client-side throughput endpoint belong to this lab experiment. [Kedify HTTP scaler](https://github.com/kedify/keda/blob/v2.21.0-3/pkg/scalers/kedify_http_scaler.go#L256-L260) · [Envoy scaler](https://github.com/kedify/keda/blob/v2.21.0-3/pkg/scalers/kedify_envoy_http_scaler.go#L81-L85) · [HTTP add-on aggregation](https://github.com/kedify/http-add-on/blob/14b4e39053598692b7e020a421944710a261ef76/scaler/bridge_grpc_server.go#L96-L116).

### Verify the HTTP metric dimension

Generate owners with `python3 fixture.py --http-only` and use the standard load Job above. The two rate and two concurrency workloads then use one HTTP trigger each. Compare the HPA external average times its current replica count with the corresponding interceptor measurement over the same window. The fixture uses a one-second rate bucket and the adapter rounds the total up. The selected [HTTP add-on fix at d8d5350](https://github.com/kedify/http-add-on/pull/254/commits/d8d5350239ad671a8957732272286d312f4d746f) reports the configured dimension to the HPA. With the paired Insights collector installed, Details and Evidence show request rate, its bucket and window, in-flight requests and coverage. Chart plots rate and concurrency separately.

For the numeric control, use a single native concurrency trigger with a target of four in-flight requests per worker, a maximum of two and an approved maximum of four. Set the target when creating the fixture and verify the generated HPA also says four. Ten or eleven in flight imply three workers. Observe at least five minutes at the cap with healthy workers and changing HPA readings. All serving interceptors and managed proxy pods must report. With the external Envoy fixture, look for the reported pair and a hold explaining unknown gateway coverage. Compare live KEDR with the saved Replica ceiling after reloading the Dashboard.

After review, delete the fixture namespace to remove the load generator, clients, workers and synthetic routes.
