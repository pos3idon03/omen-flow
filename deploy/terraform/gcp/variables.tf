variable "project_id" {
  description = "The Google Cloud project."
  type        = string
}

variable "region" {
  description = "Google Cloud region. The cluster has a node pool in each of its zones."
  type        = string
  default     = "europe-west1"
}

variable "name" {
  description = "Prefix of every resource."
  type        = string
  default     = "omen"
}

variable "node_machine_type" {
  type    = string
  default = "e2-standard-4"
}

variable "nodes_per_zone_min" {
  description = "Nodes in each of the three zones of the region."
  type        = number
  default     = 1
}

variable "nodes_per_zone_max" {
  type    = number
  default = 2
}

variable "db_tier" {
  description = "Size of the Cloud SQL instance."
  type        = string
  default     = "db-custom-2-7680"
}

variable "db_disk_gb" {
  type    = number
  default = 50
}

variable "db_high_availability" {
  description = "A standby in another zone."
  type        = bool
  default     = false
}

variable "deletion_protection" {
  description = "Refuse to delete the cluster and the database. Turn off before terraform destroy."
  type        = bool
  default     = true
}

# --- The app: the same in azure, aws and gcp ---------------------------------

variable "builder_host" {
  type = string
}

variable "chat_host" {
  type = string
}

variable "admin_email" {
  type = string
}

variable "acme_email" {
  type = string
}

variable "image_tag" {
  type    = string
  default = ""
}

variable "registry_username" {
  type    = string
  default = ""
}

variable "registry_password" {
  type      = string
  default   = ""
  sensitive = true
}

variable "modules" {
  type    = list(string)
  default = ["mcp"]
}

variable "extra_values" {
  type    = string
  default = ""
}
