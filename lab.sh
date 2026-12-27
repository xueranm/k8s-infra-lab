#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export KUBECONFIG="$PWD/.kind-lab.kubeconfig"
cluster=infra-lab
ctx="kind-$cluster"
k() { kubectl --kubeconfig "$KUBECONFIG" --context "$ctx" -n infra-lab "$@"; }
rollout() { k rollout status deployment/log-api --timeout=210s; }
inspect_lab() {
  k get deploy,rs,pods,svc,pdb -o wide
  k get endpointslice -l kubernetes.io/service-name=log-api
  k get events --sort-by=.metadata.creationTimestamp | tail -n 15
}
smoke_once() {
  k exec -i deployment/log-api -- python - <<'PY'
import json
from urllib.request import urlopen
base = "http://log-api.infra-lab.svc.cluster.local"
with urlopen(base + "/ready", timeout=5) as r:
    assert json.load(r)["ready"]
with urlopen(base + "/logs", data=b'{"message":"synthetic"}', timeout=5) as r:
    assert json.load(r) == {"valid": True, "durable": False}
print("PASS: in-cluster DNS, Service and synthetic POST")
PY
}
smoke() {
  # EndpointSlice and DNS propagation can lag rollout completion.
  for attempt in 1 2 3 4 5 6; do
    if smoke_once; then return 0; fi
    sleep 3
  done
  return 1
}
case "${1:-help}" in
  up)
    # Refuse to adopt an existing cluster.
    clusters=$(kind get clusters)
    if grep -qx "$cluster" <<< "$clusters" || [[ -e "$KUBECONFIG" ]]; then
      echo "Name or kubeconfig already exists. Inspect before reusing." >&2
      exit 1
    fi
    docker build -t log-api:lab .
    kind create cluster --name "$cluster" --config kind.yaml --kubeconfig "$KUBECONFIG" --wait 180s
    kind load docker-image log-api:lab --name "$cluster"
    k apply -f namespace.yaml
    k apply --dry-run=server -f workload.yaml
    k apply -f workload.yaml
    k scale deployment/log-api --replicas=3
    rollout
    inspect_lab
    smoke
    ;;
  smoke) smoke ;;
  status) inspect_lab ;;
  scale)
    k scale deployment/log-api --replicas=5
    rollout
    inspect_lab
    ;;
  fail-ready)
    rollout
    k set env deployment/log-api FAIL_READY=1
    echo "New ReplicaSet should stall with a Running, unready Pod. Use status, then recover."
    ;;
  fail-schedule)
    rollout
    k patch deployment/log-api --type=merge -p '{"spec":{"template":{"spec":{"nodeSelector":{"lab.invalid/target":"absent"}}}}}'
    echo "Expect FailedScheduling. Use status, then recover."
    ;;
  recover)
    # Do not undo an unrelated release if this command is repeated.
    k get deployment log-api -o json | python3 -c '
import json, sys
spec = json.load(sys.stdin)["spec"]["template"]["spec"]
bad = any(e.get("name") == "FAIL_READY" and e.get("value") == "1"
          for e in spec["containers"][0].get("env", []))
if not bad and spec.get("nodeSelector", {}).get("lab.invalid/target") != "absent":
    sys.exit("No active lab fault")
'
    k rollout undo deployment/log-api
    rollout
    smoke
    ;;
  down)
    [[ -s "$KUBECONFIG" ]] || { echo "No dedicated lab kubeconfig" >&2; exit 1; }
    kubectl --kubeconfig "$KUBECONFIG" config get-contexts -o name | grep -qx "$ctx"
    kind delete cluster --name "$cluster"
    rm -f "$KUBECONFIG"
    ;;
  *) echo "bash lab.sh up | status | smoke | scale | fail-ready | fail-schedule | recover | down" ;;
esac
