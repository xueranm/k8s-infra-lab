# Kubernetes infrastructure lab

Practice on a disposable three-node kind cluster. Then inspect a three-zone Amazon EKS Auto Mode deployment. Both paths use the same synthetic HTTP log validator. A successful response only confirms input validation. The app stores no messages, serves no real customer traffic and has no Kafka dependency.

## Run locally

Install a running Docker engine, Python 3.10+, Bash, [kind](https://kind.sigs.k8s.io/docs/user/quick-start/) and a [compatible kubectl](https://kubernetes.io/docs/tasks/tools/). On macOS with Docker Desktop running, Homebrew provides `kind` and `kubectl`. Allocate space for a control plane and two workers. Use a fresh clone and an unused cluster name `infra-lab`.

```bash
python3 -B -m unittest -v
bash lab.sh up
bash lab.sh status
bash drills.sh
```

`up` builds the image, creates kind with an isolated kubeconfig, loads the image into the nodes, enables restricted Pod admission in one namespace, validates manifests on the server and scales to three replicas. It checks in-cluster DNS, Service routing, readiness and a synthetic POST. `drills.sh` scales to five, exercises both faults below, verifies old capacity and rolls each one back. It leaves five healthy replicas on success. Failures leave evidence available for inspection.

```mermaid
flowchart TD
  A[Deployment] --> B[ReplicaSet]
  B --> C[Pods on workers]
  D[ClusterIP Service] -->|eligible endpoints| C
  E[Optional private NLB] -->|IP targets| C
  F[CPU HPA on EKS] --> A
  G[Pending Pods] --> H[EKS Auto Mode]
  H --> I[Worker capacity]
```

### Investigate by hand

Run one fault at a time. `recover` undoes the last revision only when it detects the lab fault. Do not make an unrelated template change during a drill.

```bash
export KUBECONFIG="$PWD/.kind-lab.kubeconfig"
kubectl --context kind-infra-lab -n infra-lab get pods -w
# In another terminal in this directory
bash lab.sh fail-ready
bash lab.sh status
bash lab.sh recover
bash lab.sh fail-schedule
bash lab.sh status
bash lab.sh recover
```

| Fault | Evidence | Why the old version still serves |
| --- | --- | --- |
| FAIL_READY=1 | New Pod Running, readiness returns 503, liveness stays healthy. | maxUnavailable is zero, maxSurge is one and the new Pod is ineligible. |
| Unmatched nodeSelector | New Pod Pending with FailedScheduling and no assigned node. | The old ReplicaSet remains at its target count until the replacement is available. |

For a live request, use the first terminal with the dedicated kubeconfig. Stop the watch, then run the port forward. In a separate terminal use curl. Port forwarding selects a Pod and bypasses normal Service routing. The smoke test above exercises that route.

```bash
kubectl --context kind-infra-lab -n infra-lab port-forward svc/log-api 18080:80
# Second terminal
curl -fsS http://127.0.0.1:18080/
curl -fsS -H 'Content-Type: application/json' -d '{"message":"demo"}' http://127.0.0.1:18080/logs
curl -fsS http://127.0.0.1:18080/metrics
```

Counters are in memory per replica. A SIGTERM sets readiness false, rejects new POSTs, allows five seconds for draining and then stops the server. Tune shutdown against real clients and load balancer deregistration before production.

**Clean up** with `bash lab.sh down`. In a terminal where you explicitly exported the lab kubeconfig, restore your previous environment or open a new terminal before other work.

## AWS and production review

Read [AWS.md](AWS.md) before creating resources. [infra.yaml](infra.yaml) provisions a new VPC, three NAT gateways, dedicated roles, a restricted API endpoint, EKS Auto Mode, control plane logs, Metrics Server and ECR. This is a billable sandbox. CI never contacts AWS to create resources. The optional [TLS Service](internal-nlb.yaml.in) is internal.

The image uses a small Python standard-library test server. Do not expose it publicly or send real logs. The sample has no application authentication, persistent queue, production-grade concurrency controls, enforced network isolation, tracing backend or disaster recovery system. Soft spread preferences cannot guarantee zone coverage. For production, review those gaps, pin build inputs, add admission and supply chain checks, verify independent failure domains and test restoration.

[Architecture](https://kubernetes.io/docs/concepts/overview/components/) · [Readiness and liveness](https://kubernetes.io/docs/concepts/workloads/pods/probes/) · [Disruptions](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/) · [EKS best practices](https://docs.aws.amazon.com/eks/latest/best-practices/introduction.html)
