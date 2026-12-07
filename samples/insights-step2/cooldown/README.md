# ScaledObject cooldown on two trigger types

The fixture creates a dedicated namespace, two identical workers with a 16-second readiness delay, and Redis and HTTP metrics triggers. Both workers start at zero with a two-second poll and ten-second KEDA cooldown. The fixture declares an eight-second readiness objective after activation and an extra idle-time budget of 40 seconds per idle period.

Run these commands from this directory with the dedicated lab kubeconfig selected. The pulse script writes finite synthetic signals inside the fixture. The observation script records only the two workers. Start the observations before the pulses.

```sh
python3 fixture.py | kubectl --context kedify-rightsizing-lab create -f -
kubectl --context kedify-rightsizing-lab -n insights-step2-cooldown rollout status deployment/insights-step2-signal
python3 observe.py --kubeconfig "$KUBECONFIG" --seconds 450 > observations.jsonl &
kubectl --context kedify-rightsizing-lab -n insights-step2-cooldown exec -i deployment/insights-step2-signal -c redis -- sh -s < pulses.sh | tee pulses.log
wait
```

A 34-second active pulse alternates with 26–28 quiet seconds. During a separate run, start live `kedr scaling` for each owner with `--observe 7m --interval 5s`. Compare its findings with the saved managed results. For a live intervention test, use `python3 fixture.py --comparison REDIS_SECONDS HTTP_SECONDS` with the two saved values and create the emitted resources. The new workers run alongside both controls on identical pulses. Start collection before the first pulse with all four workers at zero. Count ready workers at each returning pulse, time to first readiness, and whether both eventually return to zero. The first pulse after a long idle period still needs a cold start.


For a minimum-replica control, create the resources emitted by `python3 fixture.py --floor`. Run the pulse command above while observing the floor control. Its target is ten units per worker and the test signal is at most one unit. The ScaledObject keeps two workers ready. The HPA downscale stabilization window is zero in this control so the minimum constraint can be observed independently. Review requires five minutes of explicit HPA floor constraints and active demand observed at least a minute apart within that window. Quiet periods alone produce no minimum finding. The result asks the owner to check availability requirements before lowering the minimum.

Use `python3 compare.py pulses.log observations.jsonl` with the paired run to count returns with a ready worker. The recorded AKS comparison saw five returns per trigger. With a ten-second cooldown, Redis had a first ready worker 17.6–20.4 seconds after the returning pulses and HTTP metrics took 18.3–19.9 seconds. At the saved 42-second Redis and 40-second HTTP cooldowns each worker was ready on all five returns. Both later reached zero. These timings describe the synthetic fixture and include the readiness sampling interval.
