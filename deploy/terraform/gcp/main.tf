# GKE Standard with Dataplane V2 (network policies), Filestore for the shared files, and Cloud SQL
# for PostgreSQL on a private IP. Redis runs in the cluster, on a disk. Standard, not
# Autopilot: Autopilot refuses the privileged pod of the sandbox.

resource "google_project_service" "this" {
  for_each = toset([
    "compute.googleapis.com",
    "container.googleapis.com",
    "sqladmin.googleapis.com",
    "servicenetworking.googleapis.com",
    "file.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "random_password" "db" {
  length  = 32
  special = false
}

# --- Network ------------------------------------------------------------------

resource "google_compute_network" "this" {
  name                    = var.name
  auto_create_subnetworks = false
  depends_on              = [google_project_service.this]
}

resource "google_compute_subnetwork" "nodes" {
  name                     = "${var.name}-nodes"
  network                  = google_compute_network.this.id
  region                   = var.region
  ip_cidr_range            = "10.30.0.0/20"
  private_ip_google_access = true

  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = "10.32.0.0/14"
  }
  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = "10.36.0.0/20"
  }
}

# The nodes have no public address: they reach the internet (images, models) through NAT.
resource "google_compute_router" "this" {
  name    = var.name
  network = google_compute_network.this.id
  region  = var.region
}

resource "google_compute_router_nat" "this" {
  name                               = var.name
  router                             = google_compute_router.this.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

# Cloud SQL lives in a network of Google, reached by peering.
resource "google_compute_global_address" "services" {
  name          = "${var.name}-services"
  network       = google_compute_network.this.id
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 20
}

resource "google_service_networking_connection" "this" {
  network                 = google_compute_network.this.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.services.name]
  # Google removes the peering itself once Cloud SQL is gone; deleting it first fails.
  deletion_policy = "ABANDON"
}

# --- Kubernetes ---------------------------------------------------------------

resource "google_service_account" "nodes" {
  account_id   = "${var.name}-gke-nodes"
  display_name = "Nodes of ${var.name}"
}

resource "google_project_iam_member" "nodes" {
  project = var.project_id
  role    = "roles/container.defaultNodeServiceAccount"
  member  = "serviceAccount:${google_service_account.nodes.email}"
}

resource "google_container_cluster" "this" {
  name                = var.name
  location            = var.region
  network             = google_compute_network.this.id
  subnetwork          = google_compute_subnetwork.nodes.id
  networking_mode     = "VPC_NATIVE"
  datapath_provider   = "ADVANCED_DATAPATH"
  deletion_protection = var.deletion_protection

  # The node pool below replaces the default one. Deprecated from GKE 1.36.4 on (there
  # initial_node_count = 0 does it), but it works with every version.
  remove_default_node_pool = true
  initial_node_count       = 1

  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = false
    master_ipv4_cidr_block  = "172.16.0.0/28"
  }

  release_channel {
    channel = "REGULAR"
  }

  addons_config {
    gce_persistent_disk_csi_driver_config {
      enabled = true
    }
    gcp_filestore_csi_driver_config {
      enabled = true
    }
  }
}

resource "google_container_node_pool" "default" {
  name     = "default"
  cluster  = google_container_cluster.this.id
  location = var.region

  autoscaling {
    min_node_count = var.nodes_per_zone_min
    max_node_count = var.nodes_per_zone_max
  }

  node_config {
    machine_type    = var.node_machine_type
    disk_size_gb    = 100
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }
}

# --- Postgres -----------------------------------------------------------------

resource "google_sql_database_instance" "this" {
  name                = "${var.name}-pg-${random_string.suffix.result}"
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = var.deletion_protection

  settings {
    # Enterprise Plus, the default for Postgres 16, takes other tiers.
    edition           = "ENTERPRISE"
    tier              = var.db_tier
    disk_size         = var.db_disk_gb
    disk_autoresize   = true
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.this.id
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }
  }

  depends_on = [google_service_networking_connection.this]
}

resource "google_sql_database" "app" {
  name     = "omen"
  instance = google_sql_database_instance.this.name
}

resource "google_sql_user" "admin" {
  name     = "omenadmin"
  instance = google_sql_database_instance.this.name
  password = random_password.db.result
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

  # Built into GKE with the Filestore driver. A Basic HDD instance has at least 1 TiB.
  rwx_storage_class = "standard-rwx"
  data_size         = "1Ti"

  database = {
    host = google_sql_database_instance.this.private_ip_address
    port = 5432
    name = google_sql_database.app.name
    user = google_sql_user.admin.name
  }
  database_password = random_password.db.result

  depends_on = [google_container_node_pool.default]
}
