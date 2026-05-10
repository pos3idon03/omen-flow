#!/bin/sh
set -e

cp /etc/nginx/conf.d/default.conf /tmp/default.conf

NAMESERVER=$(awk '/^nameserver/{print $2; exit}' /etc/resolv.conf)
if [ -n "$NAMESERVER" ]; then
    sed -i "s/resolver .*/resolver $NAMESERVER valid=30s ipv6=off;/" /tmp/default.conf
fi

# Rewrite upstream hostnames for Koyeb mesh DNS.
# Explicit env vars take priority; otherwise auto-detect by checking if
# we're outside Docker Compose (resolver != 127.0.0.11).
KOYEB_BACKEND_APP="${KOYEB_BACKEND_APP:-omen-flow}"

if [ -z "$BACKEND_UPSTREAM" ] && [ "$NAMESERVER" != "127.0.0.11" ]; then
    BACKEND_UPSTREAM="workflow-builder-backend.${KOYEB_BACKEND_APP}.internal:8000"
fi
if [ -z "$AUTH_UPSTREAM" ] && [ "$NAMESERVER" != "127.0.0.11" ]; then
    AUTH_UPSTREAM="auth-gateway.${KOYEB_BACKEND_APP}.internal:8100"
fi

if [ -n "$BACKEND_UPSTREAM" ]; then
    sed -i "s|workflow-builder-backend:8000|$BACKEND_UPSTREAM|g" /tmp/default.conf
fi

if [ -n "$AUTH_UPSTREAM" ]; then
    sed -i "s|auth-gateway:8100|$AUTH_UPSTREAM|g" /tmp/default.conf
fi

sed -i 's|include /etc/nginx/conf.d/\*\.conf;|include /tmp/default.conf;|' /etc/nginx/nginx.conf

# Generate runtime config so Vite env vars can be overridden at container start.
cat > /usr/share/nginx/html/runtime-config.js <<JSEOF
window.__RUNTIME_CONFIG__ = {
  VITE_NANGO_PUBLIC_URL: "${VITE_NANGO_PUBLIC_URL:-}",
  VITE_NANGO_CONNECT_URL: "${VITE_NANGO_CONNECT_URL:-}"
};
JSEOF

exec nginx -g 'daemon off;'
