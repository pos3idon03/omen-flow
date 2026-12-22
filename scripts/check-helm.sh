#!/usr/bin/env bash
# Lints the Helm chart and checks what it makes against the schemas of Kubernetes, with the
# defaults and with each file of deploy/helm/omen-flow/ci/. Needs helm and kubeconform.
set -euo pipefail
cd "$(dirname "$0")/../deploy/helm/omen-flow"

KUBE_VERSION="${KUBE_VERSION:-1.31.0}"

helm lint . --set auth.seedAdminEmail=admin@example.com
for values in "" ci/*.yaml; do
  if [ -n "$values" ]; then args=(-f "$values"); else args=(--set auth.seedAdminEmail=admin@example.com); fi
  echo "== ${values:-defaults}"
  # Route and ServiceMonitor are not in the schemas of Kubernetes.
  helm template omen . --namespace omen --kube-version "$KUBE_VERSION" "${args[@]}" \
    | kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version "$KUBE_VERSION" -
done
