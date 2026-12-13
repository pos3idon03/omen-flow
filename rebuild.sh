#!/usr/bin/env bash
set -euo pipefail

# Usage: ./rebuild.sh [--pull] [--no-cache] [--down] [service ...]
#   --pull      Pull latest upstream images before building
#   --no-cache  Build frontend images without Docker layer cache
#   --down      Tear down containers first (old behaviour)
#   service     One or more service names; omit for all services

FRONTENDS=(workflow-builder-frontend chat-frontend)

IMAGE_SERVICES=(
    redis arq-ui neo4j
    checkpoint-db phoenix-db phoenix
    prometheus loki promtail grafana cadvisor redis-exporter
)

DO_PULL=false
DO_NO_CACHE=false
DO_DOWN=false
SERVICES=()

for arg in "$@"; do
    case "$arg" in
        --pull)     DO_PULL=true ;;
        --no-cache) DO_NO_CACHE=true ;;
        --down)     DO_DOWN=true ;;
        *)          SERVICES+=("$arg") ;;
    esac
done

echo "Building sandbox-base image..."
docker build -t sandbox-base:latest -f sandbox-service/Dockerfile.sandbox sandbox-service/

if [ ${#SERVICES[@]} -eq 0 ]; then
    # ── Full rebuild ───────────────────────────────────────────────
    if $DO_DOWN; then
        echo "Tearing down all services..."
        docker compose down
    fi

    if $DO_PULL; then
        echo "Pulling image-based services..."
        # No names: naming a service turns its profile on. This way only modules in
        # use are pulled, and nothing asks for the password of another one.
        docker compose pull --ignore-buildable
    fi

    if $DO_NO_CACHE; then
        echo "Building frontends (no-cache)..."
        docker compose build --no-cache "${FRONTENDS[@]}"
    fi

    echo "Building & (re)starting all services..."
    docker compose up -d --build --remove-orphans
else
    # ── Selective rebuild ──────────────────────────────────────────
    if $DO_DOWN; then
        echo "Tearing down services: ${SERVICES[*]}..."
        docker compose rm -fsv "${SERVICES[@]}"
    fi

    NO_CACHE=()
    CACHED=()
    PULL=()
    for svc in "${SERVICES[@]}"; do
        is_frontend=false
        for fe in "${FRONTENDS[@]}"; do
            [[ "$svc" == "$fe" ]] && is_frontend=true && break
        done
        is_image=false
        for img in "${IMAGE_SERVICES[@]}"; do
            [[ "$svc" == "$img" ]] && is_image=true && break
        done
        if $is_frontend; then
            NO_CACHE+=("$svc")
        elif $is_image; then
            PULL+=("$svc")
        else
            CACHED+=("$svc")
        fi
    done

    if $DO_PULL && [ ${#PULL[@]} -gt 0 ]; then
        echo "Pulling images: ${PULL[*]}..."
        docker compose pull "${PULL[@]}"
    fi
    if $DO_NO_CACHE && [ ${#NO_CACHE[@]} -gt 0 ]; then
        echo "Building frontends (no-cache): ${NO_CACHE[*]}..."
        docker compose build --no-cache "${NO_CACHE[@]}"
    fi
    if [ ${#CACHED[@]} -gt 0 ]; then
        echo "Building backends (cached): ${CACHED[*]}..."
        docker compose build "${CACHED[@]}"
    fi

    docker compose up -d "${SERVICES[@]}"
fi

echo "Done."
