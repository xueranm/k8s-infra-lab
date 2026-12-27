#!/usr/bin/env bash
# Exercise both failure modes in the disposable kind cluster only.
set -euo pipefail
cd "$(dirname "$0")"
export KUBECONFIG="$PWD/.kind-lab.kubeconfig"
k() { kubectl --context kind-infra-lab -n infra-lab "$@"; }
bash lab.sh scale
for fault in fail-ready fail-schedule; do
  bash lab.sh "$fault"
  found=no
  for attempt in {1..45}; do
    if k get pods -l app=log-api -o json | python3 -c '
import json, sys
pods = json.load(sys.stdin)["items"]
def matches(p):
    conditions = {c["type"]: c for c in p["status"].get("conditions", [])}
    if sys.argv[1] == "fail-schedule":
        return conditions.get("PodScheduled", {}).get("reason") == "Unschedulable"
    bad = any(e.get("name") == "FAIL_READY" and e.get("value") == "1"
              for e in p["spec"]["containers"][0].get("env", []))
    started = any(c.get("started") for c in p["status"].get("containerStatuses", []))
    return bad and started and conditions.get("Ready", {}).get("status") == "False"
sys.exit(0 if any(matches(p) for p in pods) else 1)
' "$fault"; then
      found=yes
      break
    fi
    sleep 2
  done
  bash lab.sh status
  [[ "$found" == yes ]]
  [[ "$(k get deploy log-api -o jsonpath='{.status.availableReplicas}')" == 5 ]]
  bash lab.sh smoke
  bash lab.sh recover
done
