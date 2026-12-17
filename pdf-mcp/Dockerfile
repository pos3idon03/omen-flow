FROM python:3.12-slim

WORKDIR /app

# Fonts as wide as those that Gotenberg prints with, to measure how much text fits a page.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-liberation fonts-crosextra-carlito \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip

COPY pyproject.toml ./
COPY src ./src

RUN pip install --no-cache-dir . fastapi "uvicorn[standard]"

COPY mcp_auth_middleware.py .
COPY api_server.py .

RUN mkdir -p /workdir

ENV PYTHONUNBUFFERED=1
ENV PDF_MCP_WORKDIR=/workdir

EXPOSE 8027

CMD ["python", "api_server.py"]
