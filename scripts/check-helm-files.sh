#!/usr/bin/env bash
# The Helm chart carries copies of files that docker-compose.yml mounts: a chart reads only its own folder.
# Change the original, then copy it into deploy/helm/omen-flow/files/. Names each copy that differs.
set -u
cd "$(dirname "$0")/.." || exit 1

failed=0
while read -r original copy; do
  if ! cmp "$original" "deploy/helm/omen-flow/files/$copy"; then
    failed=1
  fi
done <<'FILES'
deploy/db/gateway.conf gateway.conf
searxng/settings.yml searxng-settings.yml
FILES
exit "$failed"
