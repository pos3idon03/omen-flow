# Kubernetes and OpenShift

The chart in [`omen-flow/`](omen-flow) runs the services of `docker-compose.yml` on a Kubernetes
cluster (1.25 or newer: AKS, EKS, GKE, k3s, ...) or on OpenShift 4. The modules of Compose
(`mcp`, `crawl`, `sandbox`, ...) are switches in [`values.yaml`](omen-flow/values.yaml), which
describes every setting.

| Compose | Here |
|---|---|
| `docker compose up --build` builds the images | [`.github/workflows/images.yml`](../../.github/workflows/images.yml) builds them and pushes them to `ghcr.io/<owner>/omen-flow-<name>` |
| `db-migrate` | the job `db-setup-*` (image `omen-flow-db-setup`, from [`deploy/db/Dockerfile`](../db/Dockerfile)), at every install and upgrade. The pods that use the database wait for it |
| volumes `shared-files` and `file-storage` | the claim `data` (folders `shared` and `files`) |
| `.env` | `values.yaml` and the Secret `<release>-secrets` |
| Caddy | an Ingress (or Routes on OpenShift) and your ingress controller |
| the networks `mcp-internal`, `sandbox-internal`, `crawl`, `mcp-runner` | NetworkPolicies |
| `sandbox-service` with the Docker socket of the computer | `sandbox-service` with a Docker daemon in its own pod |
| profile `monitoring` | your Prometheus: `serviceMonitor.enabled` |

Install one release per namespace: the services keep their names from Compose (`redis`,
`app-db`, `mcp-excel`, ...), as the backend finds them by those names.

## 1. Images

Push a tag, or run the workflow **Images** by hand with a version:

```bash
git tag v0.1.0 && git push origin v0.1.0
```

It pushes every image as `ghcr.io/<owner>/omen-flow-<name>:0.1.0`. Set `image.tag` to the same
version, unless it is the `appVersion` of [`Chart.yaml`](omen-flow/Chart.yaml).

The packages of a private repository are private. Then give the cluster a pull secret: a GitHub
token with `read:packages`.

```bash
kubectl create namespace omen
kubectl -n omen create secret docker-registry ghcr \
  --docker-server=ghcr.io --docker-username=<github user> --docker-password=<token>
```

and in your values: `imagePullSecrets: [{name: ghcr}]`. With another registry, push the images
there and set `image.registry`.

## 2. What the cluster needs

- **Storage.** A default StorageClass. The claim `data` is shared by the backend, the worker and
  the tool servers, so it must be `ReadWriteMany` (Azure Files, EFS, Filestore, CephFS, NFS, ...),
  unless all of them run on one node: then `persistence.data.accessMode: ReadWriteOnce` is enough.
- **An ingress controller** and a certificate for both names (cert-manager, or `ingress.tlsSecretName`).
  The defaults of `ingress.annotations` are for ingress-nginx: answers arrive as server-sent
  events, so the controller must not buffer them and must allow 300 seconds without data.
- **NetworkPolicy** is enforced only by a network plugin that supports it (Calico, Cilium,
  OVN-Kubernetes, the AKS, EKS and GKE policy options). Without one the policies do nothing.
- **Pod Security.** Every pod meets the `restricted` level, except the sandbox (below).

## 3. Values

A file of your own, kept out of git, for example `omen-values.yaml`:

```yaml
image:
  tag: "0.1.0"
imagePullSecrets: [{name: ghcr}]

urls:
  builder: https://builder.example.com
  chat: https://chat.example.com

ingress:
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt
    nginx.ingress.kubernetes.io/proxy-buffering: "off"
    nginx.ingress.kubernetes.io/proxy-read-timeout: "300"
    nginx.ingress.kubernetes.io/proxy-send-timeout: "300"
    nginx.ingress.kubernetes.io/proxy-body-size: "50m"
  tlsSecretName: omen-flow-tls

auth:
  seedAdminEmail: admin@example.com

# A model, with its key in a Secret of your own:
#   kubectl -n omen create secret generic llm-keys --from-literal=GEMINI_API_KEY=...
app:
  env:
    LLM_MODEL: gemini/gemini-2.5-flash
  envFromSecrets: [llm-keys]

mcp:
  enabled: true
```

The webhooks of Telegram and Slack are `<urls.builder>/api`: the builder passes `/api` to the
backend. The frontends answer 404 for `/api/metrics`, `/api/docs` and the queue status themselves.

## 4. Install

```bash
helm upgrade --install omen deploy/helm/omen-flow -n omen -f omen-values.yaml
kubectl -n omen get pods -w
```

The first install makes the Secret `omen-secrets` with random keys and passwords, and the
administrator `auth.seedAdminEmail`. Its password:

```bash
kubectl -n omen get secret omen-secrets -o jsonpath='{.data.SEED_ADMIN_PASSWORD}' | base64 -d; echo
```

Sign in, change it, and keep a copy of the Secret with your backups: without `ENCRYPTION_KEY` the
stored keys of models and bots cannot be read.

### Secrets

The chart keeps the values of its Secret at every `helm upgrade`. Give one with
`--set secrets.values.TOTP_ENCRYPTION_KEY=...` (or a values file kept apart), for example when you
move an installation from Compose: use the values of its `.env`.

With Argo CD, Flux or anything else that renders the chart without a cluster, the chart cannot
read its Secret back and would make new keys at every sync. Make the Secret yourself (with
Sealed Secrets, External Secrets, ...) and set `secrets.existingSecret`. It needs these keys:

| Key | What |
|---|---|
| `JWT_SECRET`, `AUTH_SERVICE_KEY`, `MCP_INTERNAL_API_KEY`, `SANDBOX_API_KEY`, `CRAWL4AI_API_TOKEN`, `MCP_RUNNER_API_KEY` | letters and digits: `openssl rand -hex 32` |
| `REDIS_PASSWORD`, `APP_DB_PASSWORD`, `APP_DB_AUTHENTICATOR_PASSWORD`, `AUTH_DB_PASSWORD`, `CHECKPOINT_DB_PASSWORD`, `NEO4J_PASSWORD`, `PHOENIX_DB_PASSWORD` | letters and digits, as they go into connection addresses |
| `ENCRYPTION_KEY` | `openssl rand -base64 32 \| tr '+/' '-_'` |
| `TOTP_ENCRYPTION_KEY` | `openssl rand -base64 32` |
| `SEED_ADMIN_PASSWORD` | the first password of the administrator |
| `SMTP_PASSWORD` | may be empty |
| `CHECKPOINT_DB_URI` | only with `checkpointDb.enabled: false` |

## 5. Managed databases

The bundled Postgres and Redis keep their data on a volume each, without replicas or backups of
their own. For production, use the Postgres of your cloud. [`deploy/terraform`](../terraform)
sets this up on Azure, AWS and Google Cloud.

```yaml
appDb:
  enabled: false
  user: omenadmin       # the admin of the server: may create roles and databases
  database: omen
  external: {host: omen-pg.postgres.database.azure.com, port: 5432}
  # APP_DB_PASSWORD in the Secret, or --set secrets.values.APP_DB_PASSWORD=...
checkpointDb:
  enabled: false
  external: {database: checkpoints}   # on the same server; db-setup creates it
```

The app database needs Postgres 16 with pgvector, pgcrypto and uuid-ossp allowed (on Azure: the
server parameter `azure.extensions`). The job `db-setup` makes the roles that PostgREST and the
auth-gateway sign in with, and applies the migrations. It needs no superuser: the admin of Azure
Database for PostgreSQL, RDS or Cloud SQL is enough. Such an admin cannot give a role BYPASSRLS,
so the job gives the backend's role a policy on each table with row level security instead.

Instead of `checkpointDb.external.database`, any Postgres works for the checkpoints: put its
address as `CHECKPOINT_DB_URI` in the Secret.

Redis can be your own too (`redis.enabled: false`, `redis.external.host`, `REDIS_PASSWORD` in
the Secret), with `appendonly yes`. It must accept connections without TLS, which rules out
ElastiCache with a password and the default settings of Azure Cache for Redis; the Terraform
of this repository keeps Redis in the cluster for that reason.

## 6. OpenShift

```yaml
openshift:
  enabled: true
```

Routes take the place of the Ingress (edge TLS, 300 s timeout), and the pods get their users from
the `restricted-v2` SCC: the images of this repository work with any user of group 0. Two modules
need more:

- `sandbox`: its Docker daemon is privileged. Give the service account of the namespace the
  `privileged` SCC (`oc adm policy add-scc-to-user privileged -z default -n omen`), or leave the
  sandbox off.
- `crawl4ai`: its image chooses its own user. If the pod is refused, give it the `nonroot-v2` SCC.

## 7. The sandbox

`sandbox.enabled: true` starts `sandbox-service` with a Docker daemon (`docker:dind`) in the same
pod. The conversations' containers run in that daemon, with the limits of `values.yaml`, and never
see the nodes' container runtime. The daemon is privileged, so the namespace needs the
`privileged` Pod Security level:

```bash
kubectl label namespace omen pod-security.kubernetes.io/enforce=privileged --overwrite
```

The daemon pulls `omen-flow-sandbox-base` itself, with `sandbox.imagePullSecret` (by default the
first of `imagePullSecrets`). Its NetworkPolicy lets the pod reach the internet but no private
address, also with `app.sandboxNetwork: bridge`.

## 8. Upgrading

```bash
helm upgrade omen deploy/helm/omen-flow -n omen -f omen-values.yaml --set image.tag=0.2.0
```

A new `db-setup` job applies the new migrations; the new pods wait for it, the old ones keep
serving until then. Read "7. Updating" in [`deploy/README.md`](../README.md#7-updating) for the
notes of each version: they hold here too.

The worker is always one pod, replaced with `Recreate`: at its start it takes over every job that
was at work. The backend, the gateway and the frontends can have more replicas (the gateway counts
sign-in attempts in Redis, so its replicas share one limit; with more than one, its claim
`avatars` must be `ReadWriteMany`).

## 9. Backups

What to keep: the Secret, the app database, the checkpoint database, Redis (its file holds the
plans that wait for an approval) and the claim `data`. With the bundled databases:

```bash
kubectl -n omen get secret omen-secrets -o yaml > omen-secrets.yaml   # keep it private
kubectl -n omen exec app-db-0 -- sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > app-db.dump
kubectl -n omen exec checkpoint-db-0 -- pg_dump -Fc -U checkpoint checkpoints > checkpoints.dump
```

and the volumes with the snapshots of your storage (Velero, or those of your cloud). Managed
databases have backups of their own.

## 10. Check the chart

```bash
scripts/check-helm.sh         # helm lint, and the objects against the schemas of Kubernetes
scripts/check-helm-files.sh   # the copies in omen-flow/files/ against their originals
```

Both run in the workflow **Tests**.
