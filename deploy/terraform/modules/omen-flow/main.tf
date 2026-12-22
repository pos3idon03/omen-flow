# Installs the app on a cluster: Traefik as the way in, with certificates of Let's Encrypt, and
# the chart deploy/helm/omen-flow against a managed Postgres. The same on every cloud: the
# folders azure, aws and gcp build the cluster and the database, then call this module.

locals {
  chart_path   = var.chart_path != "" ? var.chart_path : "${path.module}/../../../helm/omen-flow"
  pull_secrets = var.registry_password != "" ? [{ name = "registry" }] : []

  # The sandbox needs a privileged pod, Crawl4AI an image that chooses its own user. Every other
  # pod meets the restricted level.
  pod_security = (contains(var.modules, "sandbox") ? "privileged" :
  contains(var.modules, "crawl4ai") ? "baseline" : "restricted")

  module_values = {
    for m in ["mcp", "crawl4ai", "mcpRunner", "documentsReader", "neo4j", "sandbox", "ollama", "phoenix"] :
    m => { enabled = contains(var.modules, m) }
  }
}

resource "kubernetes_namespace_v1" "app" {
  metadata {
    name = var.namespace
    labels = {
      "pod-security.kubernetes.io/enforce" = local.pod_security
      "pod-security.kubernetes.io/warn"    = local.pod_security
    }
  }
}

resource "kubernetes_secret_v1" "registry" {
  count = var.registry_password != "" ? 1 : 0

  metadata {
    name      = "registry"
    namespace = kubernetes_namespace_v1.app.metadata[0].name
  }
  type = "kubernetes.io/dockerconfigjson"
  data = {
    ".dockerconfigjson" = jsonencode({
      auths = {
        (split("/", var.image_registry)[0]) = {
          auth = base64encode("${var.registry_username}:${var.registry_password}")
        }
      }
    })
  }
}

# One replica: it keeps the certificates on its own volume.
resource "helm_release" "traefik" {
  name             = "traefik"
  namespace        = "traefik"
  create_namespace = true
  repository       = "https://traefik.github.io/charts"
  chart            = "traefik"
  version          = var.traefik_chart_version
  timeout          = 600

  values = [yamlencode({
    deployment     = { replicas = 1 }
    updateStrategy = { type = "Recreate", rollingUpdate = { maxUnavailable = null, maxSurge = null } }
    persistence    = { enabled = true, size = "128Mi" }
    podSecurityContext = {
      runAsGroup          = 65532
      runAsNonRoot        = true
      runAsUser           = 65532
      fsGroup             = 65532
      fsGroupChangePolicy = "OnRootMismatch"
      seccompProfile      = { type = "RuntimeDefault" }
    }
    service = {
      annotations = var.load_balancer_annotations
      # Local: Traefik sees the address of the visitor, which the sign-in limits count by.
      spec = { type = "LoadBalancer", externalTrafficPolicy = "Local" }
    }
    ports = {
      web = {
        allowACMEByPass = true
        http = {
          redirections = { entryPoint = { to = "websecure", scheme = "https", permanent = true } }
        }
      }
      websecure = {
        # Uploads of large files take longer than the default minute.
        transport = { respondingTimeouts = { readTimeout = "600s" } }
        http      = { tls = { enabled = true, certResolver = "letsencrypt" } }
      }
    }
    certificatesResolvers = {
      letsencrypt = {
        acme = {
          email         = var.acme_email
          storage       = "/data/acme.json"
          httpChallenge = { entryPoint = "web" }
        }
      }
    }
  })]
}

resource "helm_release" "app" {
  name      = "omen"
  namespace = kubernetes_namespace_v1.app.metadata[0].name
  chart     = local.chart_path
  # The job db-setup and the first pull of the images.
  timeout = 1200

  values = compact([
    yamlencode(merge(local.module_values, {
      image            = { registry = var.image_registry, tag = var.image_tag }
      imagePullSecrets = local.pull_secrets
      urls = {
        builder = "https://${var.builder_host}"
        chat    = "https://${var.chat_host}"
      }
      ingress = {
        enabled   = true
        className = "traefik"
        # null removes the defaults of the chart, which are for ingress-nginx.
        annotations = {
          "nginx.ingress.kubernetes.io/proxy-buffering"      = null
          "nginx.ingress.kubernetes.io/proxy-read-timeout"   = null
          "nginx.ingress.kubernetes.io/proxy-send-timeout"   = null
          "nginx.ingress.kubernetes.io/proxy-body-size"      = null
          "traefik.ingress.kubernetes.io/router.entrypoints" = "websecure"
          "traefik.ingress.kubernetes.io/router.tls"         = "true"
        }
      }
      auth = { seedAdminEmail = var.admin_email }
      persistence = {
        data = { accessMode = "ReadWriteMany", storageClass = var.rwx_storage_class, size = var.data_size }
      }
      appDb = {
        enabled  = false
        user     = var.database.user
        database = var.database.name
        external = { host = var.database.host, port = var.database.port }
      }
      checkpointDb = {
        enabled  = false
        external = { database = "checkpoints" }
      }
    })),
    var.extra_values,
  ])

  set_sensitive = [{
    name  = "secrets.values.APP_DB_PASSWORD"
    value = var.database_password
  }]

  depends_on = [helm_release.traefik, kubernetes_secret_v1.registry]
}

data "kubernetes_service_v1" "traefik" {
  metadata {
    name      = "traefik"
    namespace = "traefik"
  }
  depends_on = [helm_release.traefik]
}
