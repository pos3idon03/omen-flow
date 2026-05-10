#!/bin/bash
set -euo pipefail

export DISPLAY=:99

# Avoid stale lock file after container crash/restart loops.
rm -f /tmp/.X99-lock

Xvfb :99 -screen 0 1280x720x24 -ac -nolisten tcp &

# Wait until the X socket is ready before starting dependent services.
for _ in $(seq 1 30); do
  if [ -S /tmp/.X11-unix/X99 ]; then
    break
  fi
  sleep 0.2
done

x11vnc -display :99 -nopw -forever -shared -rfbport 5900 &
sleep 1

websockify --web /usr/share/novnc 6080 localhost:5900 &

# Start the real Playwright MCP server on an internal port
node /app/cli.js \
    --browser chromium \
    --no-sandbox \
    --port 8022 \
    --host 127.0.0.1 \
    --viewport-size 1280x720 &

# Wait for it to be ready
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8022/mcp > /dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

# Start the auth proxy on the external port
exec node /app/mcp-auth-proxy.js
