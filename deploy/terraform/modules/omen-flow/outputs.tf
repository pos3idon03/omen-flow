output "load_balancer" {
  description = "Point both names at this address: an A record for an IP, a CNAME for a name."
  value = try(
    data.kubernetes_service_v1.traefik.status[0].load_balancer[0].ingress[0].ip,
    data.kubernetes_service_v1.traefik.status[0].load_balancer[0].ingress[0].hostname,
    "not assigned yet: run terraform apply again in a minute",
  )
}

output "admin_password_command" {
  description = "Prints the first password of the administrator."
  value       = "kubectl -n ${var.namespace} get secret omen-secrets -o jsonpath='{.data.SEED_ADMIN_PASSWORD}' | base64 -d; echo"
}
