#!/bin/bash
# Wraps the default Skyvern entrypoint and adds an MCP server process.
#
# The MCP server runs in the SAME container as the API server so it shares
# Xvfb, Chromium, and the filesystem.  start_mcp_server.py pre-builds a
# Skyvern.local(use_in_memory_db=True) singleton so browsers are launched
# directly via Playwright — cloud mode is never used.

set -e

# Xvfb is started by the original entrypoint on display :99.
# Export DISPLAY now so the MCP process inherits it — Playwright will
# use it later when a tool actually launches Chromium.
export DISPLAY=:99

echo "Starting Skyvern MCP server on port 8001 (local-only, in-memory)..."
python /opt/skyvern/start_mcp_server.py &

# Execute the original entrypoint (API server + Xvfb + VNC)
exec /app/entrypoint-skyvern.sh
