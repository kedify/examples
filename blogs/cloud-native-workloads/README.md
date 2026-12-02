# Cloud-native workloads on Kubernetes

This example accompanies *Kubernetes Says Your Pods Are Ready. Can They Keep Up?* The rate-limited NGINX workload produced the startup and burst measurements in the article. The Quarkus app demonstrates how to package Java dependencies and application code in separate image layers.

## Run the measured workload

From this directory, use a Kubernetes test cluster with NodePort 30080 available. The following commands create the resources in a dedicated namespace.

```sh
kubectl create namespace workload-guide
kubectl -n workload-guide apply -f orders.yaml
kubectl -n workload-guide rollout status deployment/orders
kubectl -n workload-guide port-forward service/orders 18080:80
```

In another terminal, run `curl -i http://127.0.0.1:18080/orders/42`. The response contains `{"id":42,"status":"shipped"}` and an `X-Replica` header identifying the Pod.

Each replica limits the order endpoint to an average of ten requests per second, with a burst allowance of one. Excess requests return HTTP 429. To try the three-replica case, run `kubectl -n workload-guide scale deployment/orders --replicas=3`. Send burst traffic through `http://orders.workload-guide.svc.cluster.local/orders/42` from inside the cluster (with the default cluster DNS domain), or use a reachable node’s port 30080. A local port-forward selects one Pod.

The [startup samples](measurements/startup.csv) give seconds from requesting a replica to each observed milestone for a cached node, an empty-cache node, and a newly provisioned worker. The [burst samples](measurements/burst.csv) record requests sent, correct replies, HTTP 429 responses and Ready replicas per second. The client opened a new connection through the Service per lookup. Demand increased from 8 to 24 lookups/s at second 4. We requested three replicas at second 10.

Stop the port-forward and remove the resources with `kubectl -n workload-guide delete -f orders.yaml`. You can then remove the empty example namespace with `kubectl delete namespace workload-guide`.

## Try the Quarkus image layers

From this directory, build the [Quarkus application](quarkus/) and start its non-root runtime image. The build downloads Maven dependencies and the two pinned base images on the first run.

```sh
docker build -t kedify-orders-example ./quarkus
docker run --rm -p 127.0.0.1:18081:8080 kedify-orders-example
```

In another terminal, run `curl --fail http://127.0.0.1:18081/orders/42`. This handler returns the text `shipped`. Change the response in [Orders.java](quarkus/src/main/java/example/Orders.java) and rebuild. Compare `docker image inspect kedify-orders-example --format '{{json .RootFS.Layers}}'` before and after the edit. The [Dockerfile](quarkus/Dockerfile) copies the libraries before the application so that an application-only change can reuse the library layer.
