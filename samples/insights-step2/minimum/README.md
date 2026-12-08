# Replica minimum comparisons

This fixture runs two CPU services under the same changing HTTP request load. Three independent Redis lists compare irregular cold returns, regular cold returns and an always-ready worker. A sixth ScaledObject uses an opaque metrics-api value as a control. Run in a disposable cluster with KEDA, Metrics Server and a Step 2 Agent. The examples create the namespace `insights-step2-minimum-lab`.

```sh
python3 fixture.py | kubectl apply -f -
ns=insights-step2-minimum-lab
kubectl -n "$ns" rollout status deployment/insights-step2-signal
kubectl -n "$ns" exec deploy/insights-step2-signal -c http -- sh -c 'echo "{\"depth\":1}" > /signal/depth'
```

Start separate `kedr scaling` observations for `insights-step2-warm`, `insights-step2-regular`, `insights-step2-reduce`, `insights-step2-two` and `insights-step2-floor`. Allow at least 16 minutes at a six-second interval for the CPU comparison. Start the Redis producer after the observers have sampled the empty lists.

```sh
kedr scaling insights-step2-warm -n "$ns" --observe=17m --interval=6s --json > warm.json &
kubectl -n "$ns" exec -i deploy/insights-step2-signal -c redis -- sh -s < bursts.sh
wait
```

Each Redis burst contains 36 items. The workers take 24 seconds to become ready and increment a counter when they actually claim a job. Compare the time from each enqueue to the first increment of `warm-claims` and `always-claims`. Compare the regular series for a possible cooldown change. The CPU services start at floors of three and two. Compare the measured peak against the target after redistributing it over one fewer worker. The opaque control can establish that the HPA was limited, but its units cannot support a lower count.

Once the managed evaluator has stored the same window, reload the Dashboard table, open each setting and export its JSON. Compare the proposed field, confidence explanation and operational warning with the live observation. Sampling times can differ. Clean up with `kubectl delete namespace insights-step2-minimum-lab`.
