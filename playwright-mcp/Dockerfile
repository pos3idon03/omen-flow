FROM mcr.microsoft.com/playwright/mcp

USER root

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        x11vnc \
        novnc \
        websockify \
        curl && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY mcp-auth-proxy.js .
COPY start.sh /start.sh
RUN sed -i 's/\r$//' /start.sh && chmod +x /start.sh

ENV MCP_PROXY_PORT=8021
ENV MCP_BACKEND_PORT=8022

EXPOSE 8021 6080

ENTRYPOINT ["/bin/bash", "/start.sh"]
