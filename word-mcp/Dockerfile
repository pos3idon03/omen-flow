FROM python:3.12-slim

WORKDIR /app

# Fonts as wide as Arial, Times New Roman and Calibri, to work out on which page each chapter stands.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-liberation fonts-crosextra-carlito \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip

COPY pyproject.toml ./
COPY src ./src

RUN pip install --no-cache-dir . fastapi "uvicorn[standard]"

COPY mcp_auth_middleware.py .
COPY api_server.py .

# Kubernetes and OpenShift start it without root, as a user of group 0: let that group write here.
RUN mkdir -p /workdir && chgrp -R 0 /app /workdir && chmod -R g=u /app /workdir

ENV PYTHONUNBUFFERED=1
ENV WORD_MCP_WORKDIR=/workdir

EXPOSE 8025

CMD ["python", "api_server.py"]
