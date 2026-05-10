#!/bin/sh
set -e

# Start the real drawio MCP server on the internal port
drawio-mcp-server --transport http --http-port 8019 --editor=false &

# Wait for it to be ready
for i in $(seq 1 30); do
  if wget -q -O /dev/null http://127.0.0.1:8019/mcp 2>/dev/null; then
    break
  fi
  sleep 0.5
done

# Start the auth proxy on the external port
exec node /app/mcp-auth-proxy.js
