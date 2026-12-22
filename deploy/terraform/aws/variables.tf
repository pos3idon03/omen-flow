variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-central-1"
}

variable "name" {
  description = "Prefix of every resource."
  type        = string
  default     = "omen"
}

variable "kubernetes_version" {
  description = "Version of EKS. null: the default of EKS."
  type        = string
  default     = null
}

variable "node_instance_types" {
  type    = list(string)
  default = ["m6i.xlarge"]
}

variable "node_count_min" {
  type    = number
  default = 2
}

variable "node_count_max" {
  type    = number
  default = 5
}

variable "db_instance_class" {
  description = "Size of the RDS instance."
  type        = string
  default     = "db.m7g.large"
}

variable "db_storage_gb" {
  type    = number
  default = 50
}

variable "db_multi_az" {
  description = "A standby in another zone."
  type        = bool
  default     = false
}

variable "deletion_protection" {
  description = "Refuse to delete the database. Turn off before terraform destroy."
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
