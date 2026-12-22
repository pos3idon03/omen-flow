variable "subscription_id" {
  description = "The Azure subscription."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "westeurope"
}

variable "name" {
  description = "Prefix of every resource."
  type        = string
  default     = "omen"
}

variable "zones" {
  description = "Availability zones of the nodes. Empty in a region without zones."
  type        = list(string)
  default     = ["1", "2", "3"]
}

variable "node_vm_size" {
  description = "Size of the nodes."
  type        = string
  default     = "Standard_D4s_v5"
}

variable "node_count_min" {
  type    = number
  default = 2
}

variable "node_count_max" {
  type    = number
  default = 5
}

variable "postgres_sku" {
  description = "Size of the Postgres server."
  type        = string
  default     = "GP_Standard_D2ds_v5"
}

variable "postgres_storage_mb" {
  type    = number
  default = 65536
}

variable "postgres_high_availability" {
  description = "A standby in another zone."
  type        = bool
  default     = false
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
