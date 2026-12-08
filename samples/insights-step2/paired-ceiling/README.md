# Two-trigger replica ceiling

Four independent ScaledObjects start at a maximum of two replicas. A local producer varies a synthetic queue between 35 and 38 items. The metrics-api trigger reads its actual queue length. A separate predictive trigger reads the matching forecast. Both targets are 10 units per worker.

| Fixture suffix | Second trigger | Approved maximum | Expected review |
| --- | --- | ---: | --- |
| numeric | metrics-api | 4 | Investigate the query units and forecast |
| control | metrics-api | 3 | Investigate the query units and forecast |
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

Only partition-bounded Kafka can corroborate a leading forecast in these fixtures. An OTel gauge alone does not establish work per replica.

Apply `fixture.py` first. Its producer serves the shared demand and forecast for one hour. Run the adapter observations while that producer is active. `adapters.py` generates a second isolated namespace with a single-node Kafka-compatible broker, the Kedify OTel add-on, and three workload owners. The OTel add-on uses the namespace's default service account to initialize its standard metrics server. The fixture creates no roles or bindings.

```sh
python3 adapters.py | kubectl --context kedify-rightsizing-lab apply -f -
kubectl --context kedify-rightsizing-lab -n insights-step2-pair-adapters exec deploy/insights-step2-pair-broker -- rpk topic create insights-step2-pair-test -p 4 -r 1
```

With idle consumers, observe the forecast-only hold. To exercise a numeric case, vary real consumer group lag between 35 and 38 records for at least six minutes. Each Kafka group has the same name as its ScaledObject. For OTel, push a varying gauge named `insights_step2_items` in the same range to the fixture's OTLP gRPC port 4317. For the two Kafka fixtures, current lag at that pressure can support four workers if four partitions can serve those consumers. The OTel fixture remains a forecast plus an opaque gauge.

For CPU comparisons, apply the output of `python3 adapters.py --mixed-cpu` after creating the adapter namespace. Each worker produces CPU demand for its first 30 minutes. Start this comparison within the first 30 minutes of the shared producer's one-hour run so the two load windows overlap. When an opaque queue gauge leads, both queue-led fixtures remain investigations. A CPU-led fixture can suggest one more worker when CPU requests and observed utilization agree and the competing reading fits that step.
