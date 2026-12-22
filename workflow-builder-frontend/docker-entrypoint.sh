#!/bin/sh
# Writes the configuration of nginx to /tmp and starts it. The image runs without root
# (also under the random user of OpenShift), so nothing here writes to /etc/nginx.
set -e

cp /etc/nginx/conf.d/default.conf /tmp/default.conf

# nginx looks the backend and the gateway up at every request, with the name server of the container.
NAMESERVER=$(awk '/^nameserver/{print $2; exit}' /etc/resolv.conf)
if [ -n "$NAMESERVER" ]; then
    case "$NAMESERVER" in *:*) NAMESERVER="[$NAMESERVER]" ;; esac
    sed -i "s/resolver .*/resolver $NAMESERVER valid=30s ipv6=off;/" /tmp/default.conf
fi

# Other addresses of the backend and the gateway (host:port). On Kubernetes they must be full
# names, such as omen-backend.omen.svc.cluster.local:8000: nginx does not use the search domains.
if [ -n "${BACKEND_UPSTREAM:-}" ]; then
    sed -i "s|workflow-builder-backend:8000|$BACKEND_UPSTREAM|g" /tmp/default.conf
fi
if [ -n "${AUTH_UPSTREAM:-}" ]; then
    sed -i "s|auth-gateway:8100|$AUTH_UPSTREAM|g" /tmp/default.conf
fi

sed 's|include /etc/nginx/conf.d/\*\.conf;|include /tmp/default.conf;|' /etc/nginx/nginx.conf > /tmp/nginx.conf

# Settings that a running container can change, read by the page (src/utils/runtimeConfig.ts).
cat > /usr/share/nginx/html/runtime-config.js <<JSEOF
window.__RUNTIME_CONFIG__ = {
  VITE_SIGNUP_ENABLED: "${VITE_SIGNUP_ENABLED:-}"
};
JSEOF

exec nginx -c /tmp/nginx.conf -g 'daemon off;'
