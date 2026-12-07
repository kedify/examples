# Replica ceilings from ready work

Four isolated ScaledObjects consume real messages from separate RabbitMQ queues. Each worker acknowledges one message after eight seconds. For 30 minutes the publisher replenishes each queue toward alternating depths of 24 and 28. The ready-work targets are ten items per worker. The percentage control has a target of 30. Each HPA has a cap of two. The workload owner approves a maximum of three.

| Owner suffix | HPA input | Expected review after five steady minutes at two ready workers |
| --- | --- | --- |
| `ready` | HTTP QueueLength with unacknowledged messages excluded | 2 → 3 |
| `mixed` | HTTP QueueLength including unacknowledged messages | Hold even with a ready-items declaration |
| `promready` | One Prometheus series reporting the current ready depth of its own queue | 2 → 3 |
| `promhold` | Queue depth as a percentage of a 32-item reference, without a demand declaration | Hold |

The `ready` and `promready` owners declare that another worker can claim their waiting messages and that the configured threshold is in messages per worker. The declaration applies to generation 1 of each new ScaledObject. The negative Prometheus control exercises a changing gauge under real collection. Its values also imply three by HPA arithmetic, within the owner budget. The units withhold the number.

On the dedicated lab, use a fresh namespace and create its disposable credentials once. The broker and metrics endpoints are cluster-local.

```sh
kubectl --context kedify-rightsizing-lab create namespace insights-step2-ready-demand
kubectl --context kedify-rightsizing-lab label namespace insights-step2-ready-demand insights.kedify.io/scrape=true
python3 fixture.py --secret | kubectl --context kedify-rightsizing-lab create -f -
python3 fixture.py | kubectl --context kedify-rightsizing-lab apply -f -
```

Wait until the four HPAs are receiving metrics at the cap. Observe each owner with the candidate KEDR. Compare the field, generation, proposal and explanation against its saved managed review after reload. The Agent can use its existing rights and the managed evaluator its existing hourly query.

```sh
kedr scaling insights-step2-ready --context kedify-rightsizing-lab -n insights-step2-ready-demand --observe=7m --interval=20s --json
kubectl --context kedify-rightsizing-lab -n insights-step2-ready-demand exec deploy/insights-step2-broker -- rabbitmqctl -q list_queues name messages_ready messages_unacknowledged
```

Delete the disposable namespace after review. The experiment demonstrates a bounded advisory decision for these workers. It does not measure a production latency benefit.
