# Two-trigger replica ceiling

Four independent ScaledObjects start at a maximum of two replicas. A local producer varies a synthetic queue between 35 and 38 items. The metrics-api trigger reads its actual queue length. A separate predictive trigger reads the matching forecast. Both targets are 10 units per worker.

| Fixture suffix | Second trigger | Approved maximum | Expected review |
| --- | --- | ---: | --- |
| numeric | metrics-api | 4 | Raise `spec.maxReplicaCount` from 2 to 4 |
| control | metrics-api | 3 | Investigate because demand supports 4 |
| http | kedify-http | 4 | Forecast alone with idle HTTP traffic |
| envoy | kedify-envoy-http | 4 | Forecast alone with idle Envoy traffic |

The current cap stays at two throughout the observation. The synthetic producer stops after one hour. The namespace needs the Kedify KEDA operator and HTTP add-on for the two HTTP fixtures.

```sh
kubectl config current-context
python3 fixture.py | kubectl --context kedify-rightsizing-lab apply -f -
kedr scaling insights-step2-pair-numeric --context kedify-rightsizing-lab -n insights-step2-paired-ceiling --observe=7m --interval=10s --json
```

Wait for the generated HPA to report both metrics and two ready replicas before starting the observation. Review the same field on each workload in Insights. The Evidence tab shows each per-replica reading, scaling target, latest HPA selection and approved maximum. The Chart tab compares signals as a percentage of their own target.

## Kafka and OTel

Apply `fixture.py` first. Its producer serves the shared demand and forecast for one hour. Run the adapter observations while that producer is active. `adapters.py` generates a second isolated namespace with a single-node Kafka-compatible broker, the Kedify OTel add-on, and three workload owners. The OTel add-on uses the namespace's default service account to initialize its standard metrics server. The fixture creates no roles or bindings.

```sh
python3 adapters.py | kubectl --context kedify-rightsizing-lab apply -f -
kubectl --context kedify-rightsizing-lab -n insights-step2-pair-adapters exec deploy/insights-step2-pair-broker -- rpk topic create insights-step2-pair-test -p 4 -r 1
```

With idle consumers, observe the forecast-only hold. To exercise a numeric case, vary real consumer group lag between 35 and 38 records for at least six minutes. Each Kafka group has the same name as its ScaledObject. For OTel, push a varying gauge named `insights_step2_items` in the same range to the fixture's OTLP gRPC port 4317. An HPA reading of 17.5–19 units per replica at two replicas, with target 10 and matching forecast, supports four workers.

For CPU comparisons, apply the output of `python3 adapters.py --mixed-cpu` after creating the adapter namespace. Each worker produces CPU demand for its first 30 minutes. Start this comparison within the first 30 minutes of the shared producer's one-hour run so the two load windows overlap. The `mixed` and `mixed-budget` owners run near 62% CPU against a 50% target. The measured queue leads with four workers, which exceeds the second owner's budget of three. The `forecast-cpu` owner runs near 52% CPU. A forecast-led pass with CPU as the only competitor holds because the HPA percentage can include usage inside its tolerance or omit missing Pod samples.
