# AKS with Cilium (network policies), Azure Files for the shared files, and Azure Database for
# PostgreSQL Flexible Server on a private subnet. Redis runs in the cluster, on a disk.

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-rg"
  location = var.location
}

resource "azurerm_virtual_network" "this" {
  name                = "${var.name}-vnet"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  address_space       = ["10.40.0.0/16"]
}

resource "azurerm_subnet" "nodes" {
  name                 = "nodes"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = ["10.40.0.0/20"]
}

resource "azurerm_subnet" "postgres" {
  name                 = "postgres"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = ["10.40.16.0/24"]

  delegation {
    name = "postgres"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

# --- Kubernetes ---------------------------------------------------------------

resource "azurerm_kubernetes_cluster" "this" {
  name                      = "${var.name}-aks"
  location                  = azurerm_resource_group.this.location
  resource_group_name       = azurerm_resource_group.this.name
  dns_prefix                = var.name
  automatic_upgrade_channel = "patch"
  node_os_upgrade_channel   = "NodeImage"

  default_node_pool {
    name                        = "default"
    vm_size                     = var.node_vm_size
    auto_scaling_enabled        = true
    min_count                   = var.node_count_min
    max_count                   = var.node_count_max
    vnet_subnet_id              = azurerm_subnet.nodes.id
    zones                       = var.zones
    temporary_name_for_rotation = "rotation"
  }

  # The node pool above, sized by the cluster autoscaler; no node auto-provisioning.
  node_provisioning_profile {
    mode = "Manual"
  }

  identity {
    type = "SystemAssigned"
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    pod_cidr            = "10.244.0.0/16"
    service_cidr        = "10.41.0.0/16"
    dns_service_ip      = "10.41.0.10"
  }

  storage_profile {
    disk_driver_enabled = true
    file_driver_enabled = true
  }
}

# The cluster makes the load balancer of Traefik in the subnet of the nodes.
resource "azurerm_role_assignment" "aks_network" {
  scope                = azurerm_virtual_network.this.id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_kubernetes_cluster.this.identity[0].principal_id
}

# --- Postgres -----------------------------------------------------------------

resource "azurerm_private_dns_zone" "postgres" {
  name                = "${var.name}.private.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.this.name
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                = "${var.name}-vnet"
  private_dns_zone_id = azurerm_private_dns_zone.postgres.id
  virtual_network_id  = azurerm_virtual_network.this.id
}

resource "azurerm_postgresql_flexible_server" "this" {
  name                          = "${var.name}-pg-${random_string.suffix.result}"
  location                      = azurerm_resource_group.this.location
  resource_group_name           = azurerm_resource_group.this.name
  version                       = "16"
  sku_name                      = var.postgres_sku
  storage_mb                    = var.postgres_storage_mb
  delegated_subnet_id           = azurerm_subnet.postgres.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  public_network_access_enabled = false
  administrator_login           = "omenadmin"
  administrator_password        = random_password.db.result
  backup_retention_days         = 14

  dynamic "high_availability" {
    for_each = var.postgres_high_availability ? [1] : []
    content {
      mode = "ZoneRedundant"
    }
  }

  lifecycle {
    # Azure chooses the zones.
    ignore_changes = [zone, high_availability[0].standby_availability_zone]
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.postgres]
}

# The extensions of the app must be allowed before the admin can create them.
resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = "VECTOR,PGCRYPTO,UUID-OSSP"
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = "omen"
  server_id = azurerm_postgresql_flexible_server.this.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# --- The app ------------------------------------------------------------------

module "app" {
  source = "../modules/omen-flow"

  builder_host      = var.builder_host
  chat_host         = var.chat_host
  admin_email       = var.admin_email
  acme_email        = var.acme_email
  image_tag         = var.image_tag
  registry_username = var.registry_username
  registry_password = var.registry_password
  modules           = var.modules
  extra_values      = var.extra_values

  # Built into AKS: Azure Files over SMB.
  rwx_storage_class = "azurefile-csi"
  load_balancer_annotations = {
    # Minutes. Answers are server-sent events that may stay silent for a while.
    "service.beta.kubernetes.io/azure-load-balancer-tcp-idle-timeout" = "30"
  }

  database = {
    host = azurerm_postgresql_flexible_server.this.fqdn
    port = 5432
    name = azurerm_postgresql_flexible_server_database.app.name
    user = azurerm_postgresql_flexible_server.this.administrator_login
  }
  database_password = random_password.db.result

  depends_on = [
    azurerm_role_assignment.aks_network,
    azurerm_postgresql_flexible_server_configuration.extensions,
  ]
}
