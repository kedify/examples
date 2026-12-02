"""Summarize paired live observations. Use pulse and observation files from the same run."""
import datetime
import json
import sys


def seconds(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


with open(sys.argv[1]) as source:
    pulses = [seconds(line.split()[0]) for line in source if line.rstrip().endswith("demand=1")]
with open(sys.argv[2]) as source:
    rows = [(seconds(row["at"]), row["workloads"]) for row in map(json.loads, source)]
if len(pulses) < 4:
    sys.exit("Need an initial pulse and three or more independent returns.")
for name in sorted(rows[-1][1]):
    ready_on_return = 0
    cold_waits = []
    for pulse, end in zip(pulses[1:], pulses[2:] + [rows[-1][0]]):
        before = [states[name] for ts, states in rows if pulse - 5 <= ts < pulse and name in states]
        after = [(ts, states[name]) for ts, states in rows if pulse <= ts < min(end, pulse + 34) and name in states]
        first_active = next((state for _, state in after if state["active"] == "True"), None)
        first_ready = next((ts for ts, state in after if state["ready"] > 0), None)
        if not before or first_active is None or first_ready is None:
            sys.exit(f"Incomplete observations for {name} at {pulse}")
        if before[-1]["ready"] > 0 and first_active["ready"] > 0:
            ready_on_return += 1
        else:
            cold_waits.append(round(first_ready - pulse, 1))
    print(name, json.dumps(dict(returns=len(pulses) - 1, readyOnReturn=ready_on_return,
                                secondsToFirstObservedReady=cold_waits,
                                finalDesired=rows[-1][1][name]["desired"])))
