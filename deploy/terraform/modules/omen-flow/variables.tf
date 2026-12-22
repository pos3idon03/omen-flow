variable "namespace" {
  description = "Namespace of the app. One installation per namespace."
  type        = string
  default     = "omen"
}

variable "image_registry" {
  description = "Where the images of .github/workflows/images.yml are."
  type        = string
  default     = "ghcr.io/pos3idon03"
}

variable "image_tag" {
  description = "Tag of the images, for example 0.1.0. Empty: the appVersion of the chart."
  type        = string
  default     = ""
}

variable "registry_username" {
  description = "Login for a private registry (for ghcr.io: a GitHub user). Empty: public images."
  type        = string
  default     = ""
}

variable "registry_password" {
  description = "Password or token for registry_username (for ghcr.io: a token with read:packages)."
  type        = string
  default     = ""
  sensitive   = true
}

variable "builder_host" {
  description = "Name of the workflow builder, for example builder.example.com."
  type        = string
}

variable "chat_host" {
  description = "Name of the chat, for example chat.example.com."
  type        = string
}

variable "admin_email" {
  description = "The first administrator. Its password is SEED_ADMIN_PASSWORD in the Secret omen-secrets."
  type        = string
}

variable "acme_email" {
  description = "Address that Let's Encrypt writes to about the certificates."
  type        = string
}

variable "rwx_storage_class" {
  description = "StorageClass that several pods can mount at once (ReadWriteMany), for the files of the app."
  type        = string
}

variable "data_size" {
  description = "Size of the shared files volume."
  type        = string
  default     = "100Gi"
}

variable "load_balancer_annotations" {
  description = "Annotations of the Service of Traefik, for the load balancer of the cloud."
  type        = map(string)
  default     = {}
}

variable "database" {
  description = "The managed Postgres 16. The user may create roles and databases, as the admin of Azure, RDS and Cloud SQL can."
  type = object({
    host = string
    port = number
    name = string
    user = string
  })
}

variable "database_password" {
  description = "Password of database.user."
  type        = string
  sensitive   = true
}

variable "modules" {
  description = "Optional parts, by their key in values.yaml of the chart: mcp, crawl4ai, mcpRunner, documentsReader, neo4j, sandbox, ollama, phoenix."
  type        = list(string)
  default     = ["mcp"]

  validation {
    condition     = alltrue([for m in var.modules : contains(["mcp", "crawl4ai", "mcpRunner", "documentsReader", "neo4j", "sandbox", "ollama", "phoenix"], m)])
    error_message = "Unknown module. Known: mcp, crawl4ai, mcpRunner, documentsReader, neo4j, sandbox, ollama, phoenix."
  }
}

variable "extra_values" {
  description = "More values for the chart, as YAML, applied last. For example a model: app.env.LLM_MODEL."
  type        = string
  default     = ""
}

variable "chart_path" {
  description = "The Helm chart of this repository."
  type        = string
  default     = ""
}

variable "traefik_chart_version" {
  description = "Version of the Traefik chart (https://traefik.github.io/charts)."
  type        = string
  default     = "43.3.1"
}
