output "load_balancer" {
  description = "Point builder_host and chat_host at this IP (A records)."
  value       = module.app.load_balancer
}

output "kubeconfig_command" {
  value = "gcloud container clusters get-credentials ${google_container_cluster.this.name} --region ${var.region} --project ${var.project_id}"
}

output "admin_password_command" {
  value = module.app.admin_password_command
}

output "postgres_host" {
  value = google_sql_database_instance.this.private_ip_address
}
