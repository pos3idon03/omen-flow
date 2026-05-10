#!/bin/sh
set -e

# Start the real firecrawl MCP server on the internal port
PORT=3001 HOST=127.0.0.1 firecrawl-mcp &

# Wait for it to be ready
for i in $(seq 1 30); do
  if wget -q -O /dev/null http://127.0.0.1:3001/mcp 2>/dev/null; then
    break
  fi
  sleep 0.5
done

# Start the auth proxy on the external port
exec node /app/mcp-auth-proxy.js
