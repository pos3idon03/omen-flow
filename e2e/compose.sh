#!/usr/bin/env bash
# `docker compose` for the stack of the end-to-end tests, for run.sh, the tests and by hand:
#   e2e/compose.sh ps
#   e2e/compose.sh logs workflow-worker
# Nothing from the .env files or the shell of the person gets in.
set -euo pipefail

E2E_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${E2E_SRC:-$(dirname "$E2E_DIR")}"
PROJECT="${E2E_PROJECT:-omen-e2e}"

# HOME and DOCKER_* say which Docker to use and how; MOCK_USERS_JSON is changed by tests that take rights away.
passed=(PATH="$PATH" HOME="$HOME")
for name in DOCKER_CONTEXT DOCKER_HOST DOCKER_CONFIG BUILDKIT_PROGRESS E2E_MOCK_USERS_JSON; do
  [ -n "${!name:-}" ] && passed+=("${name#E2E_}=${!name}")
done

exec env -i "${passed[@]}" \
  E2E_DIR="$E2E_DIR" \
  E2E_PROJECT="$PROJECT" \
  E2E_BUILDER_PORT="${E2E_BUILDER_PORT:-24000}" \
  E2E_CHAT_PORT="${E2E_CHAT_PORT:-24001}" \
  E2E_FAKES_PORT="${E2E_FAKES_PORT:-24002}" \
  docker compose --project-name "$PROJECT" --project-directory "$SRC" --env-file "$E2E_DIR/e2e.env" \
  -f "$SRC/docker-compose.yml" -f "$E2E_DIR/compose.yml" "$@"
