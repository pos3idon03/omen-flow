# Azure, AWS and Google Cloud

Each folder builds the infrastructure of one cloud and installs the app on it, in one
`terraform apply`:

| | [`azure/`](azure) | [`aws/`](aws) | [`gcp/`](gcp) |
|---|---|---|---|
| Kubernetes | AKS, Azure CNI overlay with Cilium | EKS, VPC CNI | GKE Standard, Dataplane V2 |
| Network policies | Cilium | VPC CNI (`enableNetworkPolicy`) | Dataplane V2 |
| Postgres 16 | Flexible Server, private subnet | RDS, private subnets | Cloud SQL, private IP |
| Shared files (ReadWriteMany) | Azure Files (`azurefile-csi`) | EFS (`efs`) | Filestore (`standard-rwx`) |
| Disks | Azure Disk | EBS gp3 | Persistent Disk |
| Way in | Azure Load Balancer → Traefik | Network Load Balancer → Traefik | Google L4 load balancer → Traefik |

The same module, [`modules/omen-flow`](modules/omen-flow), installs the app on all three:

- Traefik, with certificates from Let's Encrypt. HTTP is redirected to HTTPS.
- The chart [`deploy/helm/omen-flow`](../helm/omen-flow), with the managed Postgres for the app and
  the checkpoints.

Redis runs in the cluster on a disk of its own. It holds the queue and the plans that wait for an
approval.

## Before you start

1. **Images.** Push a tag (`git tag v0.1.0 && git push origin v0.1.0`). The workflow **Images**
   pushes them to `ghcr.io/<owner>/omen-flow-*:0.1.0`. While the repository is private, so are
   they: give a GitHub user and a token with `read:packages` (`registry_username`,
   `registry_password`).
2. **Tools.** Terraform 1.6 or newer, `kubectl`, and the CLI of the cloud, signed in:
   - Azure: `az login`. You need Owner, or Contributor and User Access Administrator: the
     cluster gets a role on its network.
   - AWS: `aws configure` or `aws sso login`, with rights for VPC, EKS, IAM, EFS and RDS.
   - Google Cloud: `gcloud auth application-default login`, as Owner of the project, or with
     rights for GKE, Cloud SQL, Filestore, networks, service accounts and project IAM.
3. **Two names** in a DNS zone that you control, such as `builder.example.com` and
   `chat.example.com`.

## Install

```bash
cd deploy/terraform/azure        # or aws, or gcp
cp terraform.tfvars.example terraform.tfvars
# Fill in terraform.tfvars. Keep the token out of it:
export TF_VAR_registry_password=<GitHub token with read:packages>
terraform init
terraform apply
```

A first apply takes about 20 to 30 minutes: the cluster and the database take longest. Then:

1. Point both names at the output `load_balancer`: A records for an IP (Azure, Google Cloud),
   CNAME records for a name (AWS).
2. Traefik gets the certificates as soon as the names resolve to it. Until then, browsers see
   its own certificate.
3. `terraform output -raw kubeconfig_command | sh` connects `kubectl`.
4. `terraform output -raw admin_password_command | sh` prints the first password of
   `admin_email`. Sign in and change it.

Commit `.terraform.lock.hcl` after the first `terraform init`: it pins the providers.

### Keep the state safe

The state holds the database password and the keys of the app. Each `versions.tf` has a
`backend` block, commented out: an Azure Storage account, an S3 bucket or a Cloud Storage
bucket. Create it once, uncomment the block, and run `terraform init -migrate-state`.

## Settings

The variables of each folder describe themselves (`variables.tf`). The ones you will look at:

| Variable | Default | |
|---|---|---|
| `image_tag` | the chart's appVersion | The images to run |
| `modules` | `["mcp"]` | Optional parts, by their key in the chart: `mcp`, `crawl4ai`, `mcpRunner`, `documentsReader`, `neo4j`, `sandbox`, `ollama`, `phoenix` |
| `extra_values` | | More values for the chart, as YAML, such as a model |
| Node size and count | 2–5 nodes with 4 CPUs and 16 GB each | Autoscaled |
| Database size | 2 CPUs, about 8 GB | `postgres_sku`, `db_instance_class`, `db_tier` |
| High availability of the database | off | `postgres_high_availability`, `db_multi_az`, `db_high_availability` |

A model and its key:

```bash
kubectl -n omen create secret generic llm-keys --from-literal=GEMINI_API_KEY=...
```

```hcl
extra_values = <<-YAML
  app:
    env:
      LLM_MODEL: gemini/gemini-2.5-flash
    envFromSecrets: [llm-keys]
YAML
```

### The sandbox

`modules = ["mcp", "sandbox"]` runs a Docker daemon in the pod of the sandbox, which must be
privileged. The module labels the namespace `omen` for that. It works on all three clouds,
unless a policy of your organization forbids privileged pods: Azure Policy, an AWS Service
Control Policy or admission controller, or a GKE policy controller. GKE Autopilot never allows
it, which is why `gcp/` uses GKE Standard.

## Costs to know

- **Google Cloud:** a Filestore Basic HDD instance has at least 1 TiB, which you pay for in
  full. It is the largest item of a small installation there.
- **AWS:** one NAT gateway, and the EKS control plane, cost per hour whether used or not.
- **All three:** the load balancer, the nodes and the database run all the time.

## Upgrading

```bash
terraform apply -var image_tag=0.2.0
```

Read "7. Updating" in [`deploy/README.md`](../README.md#7-updating) first. A new job applies the
migrations, then the pods roll over.

## Removing it

`terraform destroy` deletes the cluster, the database and the files. Make a backup first. The
databases of `aws/` and `gcp/` refuse to be deleted while `deletion_protection` is on; set it
to `false` and apply first. On AWS, RDS keeps a final snapshot named `<name>-pg-final`.
