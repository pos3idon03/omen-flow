FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    PYTHONUNBUFFERED=1

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        xvfb \
        xauth \
        dbus-x11 \
        curl \
        fonts-liberation \
        libnss3 \
        libatk-bridge2.0-0 \
        libdrm2 \
        libxcomposite1 \
        libxdamage1 \
        libxrandr2 \
        libgbm1 \
        libasound2 \
        libpango-1.0-0 \
        libcairo2 \
        libcups2 \
        libgtk-3-0 \
        x11vnc \
        novnc \
        websockify && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    playwright install --with-deps chromium

COPY mcp_auth_middleware.py session_pool.py mcp_server.py api_server.py start.sh ./
COPY tests/ tests/

RUN chmod +x start.sh

EXPOSE 8031 8001 5900 6080

ENTRYPOINT ["/bin/bash", "start.sh"]
