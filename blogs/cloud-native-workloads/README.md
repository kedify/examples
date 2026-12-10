# Build Kubernetes Workloads That Start Fast and Serve Reliably

This Quarkus HTTP service returns `shipped` for `GET /orders/42`. Use it to compare image layers after a code change and to roll out that change while another replica serves traffic.

## Build and deploy

From this directory, use Docker, k3d and kubectl. These commands create a local cluster named `workload-guide` and load the image directly onto its node.

```sh
docker build -t kedify-orders-example:v1 ./quarkus
k3d cluster create workload-guide --kubeconfig-switch-context=false
k3d image import kedify-orders-example:v1 -c workload-guide
kubectl --context k3d-workload-guide apply -f orders.yaml
kubectl --context k3d-workload-guide rollout status deployment/orders
kubectl --context k3d-workload-guide port-forward service/orders 18080:80
```

In another terminal, run `curl --fail http://127.0.0.1:18080/orders/42`. The two replicas run as UID 10001 with a read-only root filesystem and a writable scratch volume at `/tmp`. The process drops Linux capabilities, disables privilege escalation, and uses the runtime’s default seccomp profile. The Pod does not mount a Kubernetes API token. The readiness probe calls the same cheap, read-only handler. Stop the port-forward with Ctrl+C before the update below. A port-forward selects one Pod and closes when that Pod terminates.

## Roll out a code change

Change the response to `delivered` in [Orders.java](quarkus/src/main/java/example/Orders.java). Build a second image and compare the layer digests on the same builder.

```sh
docker build -t kedify-orders-example:v2 ./quarkus
docker image inspect kedify-orders-example:v1 kedify-orders-example:v2 --format '{{json .RootFS.Layers}}'
k3d image import kedify-orders-example:v2 -c workload-guide
```

Start an in-cluster client before changing the Deployment. It sends a new request to the Service every 0.2 seconds. Each log line shows the response body, HTTP status and total seconds. A connection failure before an HTTP response appears as status 000. Leave the client running during the rollout.

```sh
kubectl --context k3d-workload-guide run order-client --restart=Never --image=kedify-orders-example:v1 --image-pull-policy=IfNotPresent --command -- sh -c '
  while :; do
    curl -sS --max-time 2 -w " %{http_code} %{time_total}\n" http://orders/orders/42
    sleep 0.2
  done'
kubectl --context k3d-workload-guide wait --for=condition=Ready pod/order-client --timeout=90s
kubectl --context k3d-workload-guide set image deployment/orders orders=kedify-orders-example:v2
kubectl --context k3d-workload-guide rollout status deployment/orders
kubectl --context k3d-workload-guide logs order-client
```

The [Dockerfile](quarkus/Dockerfile) copies libraries separately so the new image can reuse the dependency layer. The [Deployment](orders.yaml) allows one surge Pod and waits for a new replica to become Ready before removing an old one. At shutdown, a five-second `preStop` delay gives routing time to update, then Quarkus allows up to ten seconds for active requests. Both fit in the 30-second grace period. Look for `shipped` and `delivered` in the client log and check for errors. Run `k3d cluster delete workload-guide` to remove the example cluster.

## Where the blog measurements came from

The two charts record an earlier K3s experiment with a standalone NGINX web server. The [exact benchmark manifest](measurements/nginx-benchmark.yaml) sets a known limit of ten requests per second per Pod. Use that manifest to investigate the chart data. Use the Quarkus Deployment above to try your own rollout.

The [startup samples](measurements/startup.csv) time one start each on a cached node, an empty-cache node and a new worker. The [burst samples](measurements/burst.csv) record requests sent, correct replies, HTTP 429s and Ready replicas per second. The client opened a new connection through the Service per lookup. Demand increased from 8 to 24 lookups/s at second 4. We requested three replicas at second 10.
