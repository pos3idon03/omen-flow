output "load_balancer" {
  description = "Point builder_host and chat_host at this name (CNAME records)."
  value       = module.app.load_balancer
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --region ${var.region} --name ${aws_eks_cluster.this.name}"
}

output "admin_password_command" {
  value = module.app.admin_password_command
}

output "postgres_host" {
  value = aws_db_instance.this.address
}
