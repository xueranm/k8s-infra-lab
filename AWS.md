# From an empty AWS sandbox to a private log API

## AWS sandbox · three zones on EKS Auto Mode

**Cost and access gate** · This is a billable, disposable design in commercial AWS. The stack creates a control plane, EC2 capacity on demand, three NAT gateways with public IPv4 addresses, logs and ECR. Traffic and the optional NLB add charges. Set a budget alert, choose a deletion time and use an isolated account. Alerts do not cap spend. Never use customer data or production credentials. Skip creation entirely if you only need local practice.

### 1 · Check the account, network and versions

Use Bash at the repository root, AWS CLI v2 with short-lived credentials, a compatible kubectl, Python 3, Git and Docker Buildx. The operator needs permission to deploy this template, pass roles, use EKS, ECR and CloudFormation, and create required service-linked roles. Review the template with an account administrator. Assume a dedicated sandbox role you control. Its permanent IAM role ARN receives cluster admin on this cluster. An STS session ARN is unsuitable for the access entry.

```bash
export AWS_REGION=us-west-2
export AWS_DEFAULT_REGION="$AWS_REGION"
export AWS_PAGER=""
export STACK=infra-lab
aws sts get-caller-identity
aws ec2 describe-availability-zones --filters Name=state,Values=available Name=zone-type,Values=availability-zone --query 'AvailabilityZones[].ZoneName'
aws eks describe-cluster-versions --version-status STANDARD_SUPPORT --query 'clusterVersions[].clusterVersion'
aws cloudformation validate-template --template-body file://infra.yaml
```

Use three distinct EKS-supported standard zones. Check EIP, NAT, VPC, EC2 and EKS quotas. Check that `10.72.0.0/16` and `172.20.0.0/16` do not overlap connected networks. The first contains three private /20s and three public /24s. The second is reserved for Services. Each private route table sends outbound traffic to a NAT in the same zone. Only private subnets go to EKS. The API has private access plus one trusted public egress /32 for this exercise. For a private-only endpoint, provision a management path first.

Fill in the following Bash inputs from the checks above. Verify that the role is the one assumed by the CLI, the address is a stable trusted public egress IPv4 and the stack name is unused. Use a clean Bash session that you can close on error.

```bash
set -euo pipefail
read -rp "Expected sandbox account ID: " LAB_ACCOUNT
export LAB_ACCOUNT
test "$(aws sts get-caller-identity --query Account --output text)" = "$LAB_ACCOUNT"
read -rp "Dedicated IAM role ARN: " ADMIN_ROLE
[[ "$ADMIN_ROLE" == "arn:aws:iam::${LAB_ACCOUNT}:role/"* ]]
read -rp "Office or VPN public IPv4 with /32: " SOURCE
read -rp "Supported EKS minor, e.g. 1.xx: " K8S
read -rp "Three AZ names, separated by spaces: " Z1 Z2 Z3
aws eks describe-addon-versions --addon-name metrics-server --kubernetes-version "$K8S" --query 'addons[].addonVersions[].addonVersion'
```

Stop if there is no compatible Metrics Server add-on or any required IAM policy is unavailable. Validate the AWS-managed policies in `infra.yaml` against the current [Auto Mode role guide](https://docs.aws.amazon.com/eks/latest/userguide/automode-get-started-cli.html). Template validation alone does not prove deployability.

### 2 · Preview and approve the stack

```bash
aws cloudformation create-change-set --stack-name "$STACK" --change-set-name initial --change-set-type CREATE --template-body file://infra.yaml --capabilities CAPABILITY_IAM --parameters \
  ParameterKey=Zone1,ParameterValue="$Z1" ParameterKey=Zone2,ParameterValue="$Z2" \
  ParameterKey=Zone3,ParameterValue="$Z3" ParameterKey=K8sVersion,ParameterValue="$K8S" \
  ParameterKey=OperatorCidr,ParameterValue="$SOURCE" ParameterKey=AdminRoleArn,ParameterValue="$ADMIN_ROLE"
aws cloudformation wait change-set-create-complete --stack-name "$STACK" --change-set-name initial
aws cloudformation describe-change-set --stack-name "$STACK" --change-set-name initial --query 'Changes[].ResourceChange.[Action,LogicalResourceId,ResourceType]' --output table
```

Look for adds only. Inspect IAM trusts, managed policies, subnets, logs and the admin role parameter. The creator does not automatically get Kubernetes admin. To cancel, delete the unexecuted change set and the empty review stack. The following command starts billing.

```bash
aws cloudformation execute-change-set --stack-name "$STACK" --change-set-name initial
aws cloudformation wait stack-create-complete --stack-name "$STACK"
aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].Outputs'
```

On failure, inspect `aws cloudformation describe-stack-events --stack-name "$STACK"` for the first failed resource. A waiter timeout is inconclusive. Check status before retrying. Common causes include IAM restrictions, unsupported zones, quotas and a failing add-on. Confirm rollback or remove the failed stack before leaving.

### 3 · Connect without changing your default kubeconfig

```bash
export KUBECONFIG="$PWD/.eks-lab.kubeconfig"
aws eks update-kubeconfig --name "$STACK" --region "$AWS_REGION" --alias eks-infra-lab --kubeconfig "$KUBECONFIG"
kubectl config current-context
kubectl --context eks-infra-lab auth can-i create deployments -n infra-lab
kubectl --context eks-infra-lab get nodepools
kubectl --context eks-infra-lab get nodes -L topology.kubernetes.io/zone
aws eks describe-addon --cluster-name "$STACK" --addon-name metrics-server --query addon.status
```

Expect the intended context, authorization and an ACTIVE add-on. Auto Mode provisions nodes for schedulable demand. A small cluster can initially have very few nodes. If access times out check the route and /32. For Unauthorized check the token and role. For Forbidden check the EKS access entry and RBAC. Allow for eventual propagation.

### 4 · Build once and promote a digest

Run from a clean Git checkout. Use a unique immutable tag per build. The command targets Linux amd64 even on Apple Silicon. The rendered Deployment selects amd64. Review base image provenance and scan findings before rollout.

```bash
output() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text; }
URI=$(output Registry)
REPO=$(output RepositoryName)
TAG="$(git rev-parse --short HEAD)-$(date +%s)"
export DOCKER_CONFIG="$(mktemp -d)"
aws ecr get-login-password | docker login --username AWS --password-stdin "${URI%%/*}"
docker buildx build --platform linux/amd64 --provenance=false --sbom=false -t "$URI:$TAG" --push .
docker logout "${URI%%/*}"
DIGEST=$(aws ecr describe-images --repository-name "$REPO" --image-ids imageTag="$TAG" --query 'imageDetails[0].imageDigest' --output text)
[[ "$DIGEST" =~ ^sha256:[a-f0-9]{64}$ ]]
aws ecr describe-image-scan-findings --repository-name "$REPO" --image-id imageDigest="$DIGEST" --query '[imageScanStatus, imageScanFindings.findingSeverityCounts]'
```

If the scan is pending, wait and check again. Adapt the check if the registry uses enhanced scanning. Stop on unresolved findings that violate your policy. This single-platform exercise disables build attestations for simple cleanup. In production generate and verify provenance and a software bill of materials, sign the digest and use a pinned base image. Keep the previous digest for rollback.

### 5 · Deploy and verify

```bash
k() { kubectl --context eks-infra-lab -n infra-lab "$@"; }
kubectl --context eks-infra-lab apply -f namespace.yaml
sed -e "s|image: log-api:lab|image: $URI@$DIGEST|" \
    -e '/^      serviceAccountName: log-api$/a\
      nodeSelector: {kubernetes.io/arch: amd64}
' workload.yaml > rendered-workload.yaml
grep -F "$DIGEST" rendered-workload.yaml
k apply --dry-run=server -f rendered-workload.yaml -f hpa.yaml
k apply -f rendered-workload.yaml -f hpa.yaml
k rollout status deployment/log-api --timeout=10m
k get deploy,rs,pods,svc,pdb,hpa -o wide
k get endpointslice -l kubernetes.io/service-name=log-api
k exec deployment/log-api -- python -c 'import urllib.request as u; print(u.urlopen("http://log-api/ready", timeout=5).read()); print(u.urlopen("http://log-api/logs", data=b"{\"message\":\"demo\"}", timeout=5).read())'
k top pods
k describe hpa log-api
```

Allow time for Metrics Server and HPA sampling. Repeat read-only checks until at least three replicas are available, the HPA has a real CPU value and a Service request succeeds. Compare Pod node names with zone labels. Soft preferences can leave replicas in fewer than three zones. Do not claim zone redundancy without verifying placement, capacity and failover. Inspect events and NodeClaims if Pods stay Pending. A first rollout can complete before the autoscaler raises the initial count.

### 6 · Optional internal TLS and DNS

Skip this step without private routing, a trusted same-region ACM certificate covering your hostname, and a private Route 53 zone associated with this VPC. This stack creates no VPN or hosted zone. An internal load balancer is billable. TLS ends at the NLB. Backend traffic is HTTP and the app has no identity check. Only synthetic data is appropriate.

```bash
read -rp "ACM certificate ARN: " CERT_ARN
read -rp "Routed private client CIDR, /24 or narrower: " CLIENT_CIDR
export CERT_ARN CLIENT_CIDR
aws acm describe-certificate --certificate-arn "$CERT_ARN" --query 'Certificate.[Status,SubjectAlternativeNames]'
python3 -B edge.py > rendered-edge.yaml
k apply --dry-run=server -f rendered-edge.yaml
k apply -f rendered-edge.yaml
k describe svc log-edge
k get svc log-edge -o jsonpath='{.status.loadBalancer.ingress[0].hostname}'
```

Wait for an ISSUED certificate before applying. Check target group health, backend security rules and ready IPs. In the private Route 53 zone create a dedicated A alias for the certificate hostname to this NLB. From an allowed client with VPC DNS resolution run `curl -fsS https://YOUR_HOST/ready` using your hostname and valid trust chain. Verify rejected access from an unauthorized test client. Check the actual source address after routing or NAT. Do not use an insecure certificate bypass.

### 7 · Release, rollback and remove resources

For a new build repeat steps 4 and 5. Inspect `k rollout history deployment/log-api`, run the smoke checks and compare latency and error rates. If a new revision regresses, use `k rollout undo deployment/log-api --to-revision=NUMBER` with a known healthy revision, then check rollout status and reconcile your source of truth. Rolling back a Deployment does not revert a database migration, HPA, Service or external config.

**Teardown only in this dedicated sandbox.** Keep account, region, stack and repository identifiers. Recheck them in the same session. If you opened another shell, restore the variables and functions above from the stack outputs, select the dedicated kubeconfig and verify the role. Remove only the private alias and VPC association you added. Delete the NLB Service first and verify that the cloud load balancer and target groups disappear while controllers are still working.

```bash
test "$(aws sts get-caller-identity --query Account --output text)" = "$LAB_ACCOUNT"
test "$(kubectl config current-context)" = eks-infra-lab
test "$(aws eks describe-cluster --name "$STACK" --query cluster.endpoint --output text)" = "$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
k delete svc log-edge --ignore-not-found --timeout=10m
kubectl --context eks-infra-lab delete namespace infra-lab --timeout=10m
test "$REPO" = "$(output RepositoryName)"
aws ecr list-images --repository-name "$REPO"
```

Review every digest. The template refuses to delete a nonempty repository. Delete only your lab images by digest, including any prior builds, after rollback is no longer needed. The following deletes the current lab digest. Repeat for other verified lab digests and confirm the repository is empty before deleting the stack.

```bash
aws ecr batch-delete-image --repository-name "$REPO" --image-ids imageDigest="$DIGEST"
aws ecr list-images --repository-name "$REPO"
```

```bash
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK"
```

Confirm deletion in the correct region. Investigate DELETE_FAILED events, residual ENIs or security groups. Verify NAT gateways, public IPs, instances, ECR, load balancers, volumes, snapshots and log groups separately. Preserve audit evidence if policy requires it. Remove only the dedicated local kubeconfig and temporary Docker config when finished. Close the lab shell to restore your usual settings.

[EKS Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/automode.html) · [EKS versions](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html) · [Metrics Server](https://docs.aws.amazon.com/eks/latest/userguide/metrics-server.html) · [Access entries](https://docs.aws.amazon.com/eks/latest/userguide/access-entries.html) · [Auto Mode NLB](https://docs.aws.amazon.com/eks/latest/userguide/auto-configure-nlb.html) · [Route 53 aliases](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-to-elb-load-balancer.html) · [EKS pricing](https://aws.amazon.com/eks/pricing/)
