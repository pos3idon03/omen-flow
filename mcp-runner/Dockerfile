FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM node:24-trixie-slim AS node

FROM python:3.12-slim-trixie

WORKDIR /app

# tini and curl start with the container's environment, which holds the key, under the same user as
# the MCP servers. A process whose file its user cannot read keeps /proc/<pid>/environ closed to them.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl git tini \
    && rm -rf /var/lib/apt/lists/* \
    && chmod 711 /usr/bin/tini /usr/bin/curl

COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=node /usr/local/bin/node /usr/local/bin/
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api_server.py runner.py ./

# OpenShift starts it as a random user of group 0, with this HOME: let that group write there too.
RUN useradd --create-home --uid 10001 --gid 0 runner && chmod -R g=u /home/runner
USER 10001

ENV PYTHONUNBUFFERED=1 \
    HOME=/home/runner \
    LANG=C.UTF-8 \
    TMPDIR=/tmp \
    XDG_CACHE_HOME=/home/runner/.cache \
    UV_CACHE_DIR=/home/runner/.cache/uv \
    npm_config_cache=/home/runner/.cache/npm

EXPOSE 8028

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1:8028/health"]

ENTRYPOINT ["tini", "--"]
# -s: the MCP servers can write to HOME, so the service must not load Python packages from there.
CMD ["python", "-s", "api_server.py"]
