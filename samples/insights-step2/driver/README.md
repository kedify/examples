# Which trigger did the HPA select?

One worker scales from one to four replicas. Redis has a target of 30 waiting items per replica. CPU has a target of 50% of the worker's request. The ScaledObject stays the same throughout. Only the fixture's queue and a short-lived CPU load flag change.

Use the dedicated lab kubeconfig, verify the context and deploy this directory's fixture.

```sh
kubectl config current-context
kubectl --context kedify-rightsizing-lab apply -f fixture.yaml
lab() { kubectl --context kedify-rightsizing-lab -n insights-step2-driver "$@"; }
redis() { lab exec deploy/insights-step2-driver-redis -- redis-cli "$@"; }
lab rollout status deploy/insights-step2-driver-worker
```

Run each phase separately and allow the HPA to refresh both readings. Start by adding queue work. The queue expires after 20 minutes.

```sh
redis EVAL 'redis.call("DEL",KEYS[1],KEYS[2]); for i=1,800 do redis.call("RPUSH",KEYS[1],"item") end; return redis.call("EXPIRE",KEYS[1],1200)' 2 insights-step2-driver-items insights-step2-driver-cpu
```

Empty the queue and enable CPU work for 15 minutes. A valid queue reading of zero lets Insights compare the two triggers and show CPU as selected.

```sh
redis EVAL 'redis.call("DEL",KEYS[1]); return redis.call("SET",KEYS[2],"hot","EX",900)' 2 insights-step2-driver-items insights-step2-driver-cpu
```

While CPU load is active, replace the list with a string for five minutes. Redis queue length becomes unreadable. The HPA can still report CPU. Insights should show **Scaling driver unknown** and explain the missing evidence.

```sh
redis SET insights-step2-driver-items wrong-type EX 300
```

Use the Step 2 KEDR build in each phase. In managed Insights, open the worker's **Scaling driver** review after the scheduled analysis. Reload and compare Details, Evidence, the observed selections in Chart and the exported JSON. The selection describes the last calculation the HPA reported. A tie, stabilization or a replica limit can affect what happened to the workload.

```sh
kedr scaling insights-step2-driver-worker -n insights-step2-driver --context kedify-rightsizing-lab --json
```

Stop the test load with `redis DEL insights-step2-driver-items insights-step2-driver-cpu`. To remove the fixture, delete the dedicated namespace. The fixture uses the Agent's existing reads of Kubernetes objects and adds no permissions.
