#!/usr/bin/env bash
# The end-to-end tests: builds the app, starts it with stand-ins for the outside, tests it and removes it again.
#
#   e2e/run.sh                         everything
#   e2e/run.sh -k approval             what comes after the options goes to pytest
#   e2e/run.sh --keep -k telegram      leave the app running afterwards (remove it with --down)
#   e2e/run.sh --commit HEAD           build from a commit, not from the working tree
#   e2e/run.sh --down                  only remove what an earlier --keep left
set -euo pipefail

E2E_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$E2E_DIR")"
PROJECT="${E2E_PROJECT:-omen-e2e}"
ARTIFACTS="$E2E_DIR/artifacts"
EXPORT="$E2E_DIR/.source"  # the files of the commit that is tested
KEEP=no COMMIT="" STARTED=no

while [ $# -gt 0 ]; do
  case "$1" in
    --keep) KEEP=yes; shift ;;
    --commit) COMMIT="$2"; shift 2 ;;
    --down) KEEP=down; shift ;;
    -h|--help) sed -n '2,9s/^# \{0,1\}//p' "$0"; exit ;;
    *) break ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }

# Containers, networks and volumes. The images stay, so that the next run is fast.
remove() {
  for project in "$PROJECT" "$PROJECT-old"; do  # the second one is made by test_deployment.py
    E2E_PROJECT="$project" "$E2E_DIR/compose.sh" --profile '*' down --volumes --remove-orphans --timeout 5 >/dev/null 2>&1 || true
  done
  # The sandbox service starts these itself, Compose does not know them. The label of the project comes from their
  # image. Not by the name of the image: after a new build that no longer finds those of the build before.
  docker ps -aq --filter "label=sandbox.session" --filter "label=com.docker.compose.project=$PROJECT" |
    xargs -r docker rm -f >/dev/null
}

finish() {
  code=$?
  trap - EXIT INT TERM
  if [ "$STARTED" = yes ]; then
    mkdir -p "$ARTIFACTS/logs"
    for service in $("$E2E_DIR/compose.sh" ps --all --services 2>/dev/null); do
      "$E2E_DIR/compose.sh" logs --no-color --timestamps "$service" > "$ARTIFACTS/logs/$service.log" 2>&1 || true
    done
    say "Logs and the screenshots of failures: $ARTIFACTS"
    if [ "$KEEP" = yes ]; then
      say "Still running: builder http://127.0.0.1:${E2E_BUILDER_PORT:-24000}, chat http://127.0.0.1:${E2E_CHAT_PORT:-24001}. Remove with e2e/run.sh --down"
    else
      say "Removing the app"
      remove
    fi
  fi
  [ "$KEEP" = yes ] || rm -rf "$EXPORT"
  exit "$code"
}

if [ "$KEEP" = down ]; then
  remove
  rm -rf "$EXPORT"
  exit
fi

trap finish EXIT
trap 'exit 130' INT TERM

if [ -n "$COMMIT" ]; then
  rm -rf "$EXPORT"
  mkdir "$EXPORT"
  git -C "$ROOT" archive "$COMMIT" | tar -x -C "$EXPORT"
  export E2E_SRC="$EXPORT"
  say "Testing $(git -C "$ROOT" log -1 --format='%h %s' "$COMMIT")"
fi

say "Python and the browser for the tests"
if [ ! -f "$E2E_DIR/.venv/ready" ] || [ "$E2E_DIR/requirements.txt" -nt "$E2E_DIR/.venv/ready" ]; then
  if command -v uv >/dev/null; then
    uv venv --quiet --clear --python 3.12 "$E2E_DIR/.venv"
    uv pip install --quiet --python "$E2E_DIR/.venv" -r "$E2E_DIR/requirements.txt"
  else
    python3 -m venv --clear "$E2E_DIR/.venv"
    "$E2E_DIR/.venv/bin/pip" install --quiet -r "$E2E_DIR/requirements.txt"
  fi
  # Do not delete the browsers of other programs on this computer
  PLAYWRIGHT_SKIP_BROWSER_GC=1 "$E2E_DIR/.venv/bin/playwright" install ${CI:+--with-deps} chromium
  touch "$E2E_DIR/.venv/ready"
fi

rm -rf "$ARTIFACTS"
STARTED=yes
remove

say "Building the images (the first time takes some minutes)"
"$E2E_DIR/compose.sh" build --quiet sandbox-base
"$E2E_DIR/compose.sh" build --quiet

say "Starting the app"
"$E2E_DIR/compose.sh" up --detach --quiet-pull

say "Testing"
cd "$E2E_DIR"
.venv/bin/pytest "$@"
