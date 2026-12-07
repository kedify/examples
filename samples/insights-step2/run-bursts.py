"""Generate three bounded singleton and recovery episodes in the isolated AKS fixture."""
import json
import subprocess
import time

NAMESPACE = "insights-step2"
WORKER = "insights-step2-worker"
QUEUE = "insights-step2-items"
CLAIMS = "insights-step2-claimed"
CONTEXT = "kedify-rightsizing-lab"


def kubectl(*args):
    cmd = ["kubectl", "--context",
           CONTEXT, "-n", NAMESPACE, *args]
    return subprocess.check_output(cmd, text=True, timeout=20).strip()


def read(*args):
    for _ in range(2):
        try:
            return kubectl(*args)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            time.sleep(1)
    return kubectl(*args)


def redis(*args):
    run = read if args[0] in ("GET", "LLEN") else kubectl
    return run("exec", "deploy/insights-step2-queue", "--", "redis-cli", "-e", "--raw", *args)


def observe(phase):
    deploy = json.loads(read("get", "deployment", WORKER, "-o", "json"))
    so = json.loads(read("get", "scaledobject", WORKER, "-o", "json"))
    raw_name, = so["status"]["externalMetricNames"]
    selector = "?labelSelector=scaledobject.keda.sh%2Fname%3D" + WORKER
    raw, = json.loads(read("get", "--raw", "/apis/external.metrics.k8s.io/v1beta1/namespaces/"
                          + NAMESPACE + "/" + raw_name + selector))["items"]
    record = {
        "phase": phase, "at": time.time(), "waiting": int(redis("LLEN", QUEUE)),
        "claimed": int(redis("GET", CLAIMS) or 0), "raw": raw["value"], "rawAt": raw["timestamp"],
        "desired": deploy["spec"]["replicas"], "ready": deploy["status"].get("readyReplicas", 0),
        "replicas": deploy["status"].get("replicas", 0),
        "revision": deploy["metadata"]["annotations"]["deployment.kubernetes.io/revision"],
        "generation": so["metadata"]["generation"],
        "active": next(c["status"] for c in so["status"]["conditions"] if c["type"] == "Active"),
    }
    print(json.dumps(record), flush=True)
    return record


def wait_for_cold(phase):
    end = time.monotonic() + 180
    cold_since = None
    while time.monotonic() < end:
        state = observe(phase)
        if state["waiting"] == state["desired"] == state["replicas"] == 0 and state["active"] == "False":
            if cold_since is None:
                cold_since = time.monotonic()
            if time.monotonic() - cold_since >= 6:
                return state
        else:
            cold_since = None
        time.sleep(4)
    raise RuntimeError("cold reset timed out")


def main():
    if kubectl("config", "current-context") != CONTEXT:
        raise RuntimeError("select the dedicated AKS lab in KUBECONFIG")
    if json.loads(kubectl("get", "so", WORKER, "-o", "json"))["spec"]["triggers"][0]["metadata"]["activationListLength"] != "1":
        raise RuntimeError("the fixture must retain its activation threshold of one")
    for episode in range(1, 4):
        before = wait_for_cold(f"cold-{episode}")
        if redis("RPUSH", QUEUE, str(episode)) != "1":
            raise RuntimeError("queue was not empty")
        end = time.monotonic() + 60
        while time.monotonic() < end:
            observe(f"singleton-{episode}")
            time.sleep(4)
        if redis("RPUSH", QUEUE, *(str(episode) for _ in range(3))) != "4":
            raise RuntimeError("singleton did not remain waiting")
        after = wait_for_cold(f"recovery-{episode}")
        if after["claimed"] - before["claimed"] != 4:
            raise RuntimeError("worker claim count differs from the submitted burst")


if __name__ == "__main__":
    main()
