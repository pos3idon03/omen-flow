output "load_balancer" {
  description = "Point builder_host and chat_host at this IP (A records)."
  value       = module.app.load_balancer
}

output "kubeconfig_command" {
  value = "az aks get-credentials --resource-group ${azurerm_resource_group.this.name} --name ${azurerm_kubernetes_cluster.this.name}"
}

output "admin_password_command" {
  value = module.app.admin_password_command
}

output "postgres_host" {
  value = azurerm_postgresql_flexible_server.this.fqdn
}
