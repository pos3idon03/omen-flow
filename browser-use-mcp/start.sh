#!/bin/bash
# Entrypoint for the browser-use-mcp container.
#
# 1. Starts Xvfb (virtual display) so Playwright/Chromium can run.
# 2. Starts x11vnc + noVNC (websockify) for live browser viewing.
# 3. Starts the Browser-Use MCP server (FastMCP, port 8001).
# 4. Starts the FastAPI proxy (port 8031) that handles auth and LLM headers.

set -e

export DISPLAY=:99

echo "Starting Xvfb on display :99..."
Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp &
XVFB_PID=$!
sleep 1

if ! kill -0 "$XVFB_PID" 2>/dev/null; then
    echo "ERROR: Xvfb failed to start"
    exit 1
fi
echo "Xvfb started (pid=$XVFB_PID)"

# --- x11vnc ---
VNC_ARGS="-display :99 -forever -shared -rfbport 5900"
if [ -n "$BROWSER_USE_VNC_PASSWORD" ]; then
    mkdir -p /tmp/vnc
    x11vnc -storepasswd "$BROWSER_USE_VNC_PASSWORD" /tmp/vnc/passwd
    VNC_ARGS="$VNC_ARGS -rfbauth /tmp/vnc/passwd"
else
    VNC_ARGS="$VNC_ARGS -nopw"
fi

echo "Starting x11vnc on port 5900..."
x11vnc $VNC_ARGS &
X11VNC_PID=$!
sleep 1

if ! kill -0 "$X11VNC_PID" 2>/dev/null; then
    echo "ERROR: x11vnc failed to start"
    exit 1
fi
echo "x11vnc started (pid=$X11VNC_PID)"

# --- noVNC (websockify) ---
NOVNC_WEB="/usr/share/novnc"
echo "Starting noVNC (websockify) on port 6080..."
websockify --web "$NOVNC_WEB" 6080 localhost:5900 &
NOVNC_PID=$!
sleep 1

if ! kill -0 "$NOVNC_PID" 2>/dev/null; then
    echo "ERROR: noVNC/websockify failed to start"
    exit 1
fi
echo "noVNC started (pid=$NOVNC_PID) — open http://localhost:6080/vnc.html"

echo "Starting Browser-Use MCP server on port 8001..."
python mcp_server.py &
MCP_PID=$!
sleep 2

if ! kill -0 "$MCP_PID" 2>/dev/null; then
    echo "ERROR: MCP server failed to start"
    exit 1
fi
echo "MCP server started (pid=$MCP_PID)"

echo "Starting Browser-Use proxy on port 8031..."
exec python api_server.py
