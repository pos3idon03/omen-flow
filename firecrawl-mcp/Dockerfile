FROM node:22-alpine

RUN npm install -g firecrawl-mcp

WORKDIR /app
COPY mcp-auth-proxy.js .
COPY start.sh .
RUN chmod +x start.sh

ENV CLOUD_SERVICE=true
ENV MCP_PROXY_PORT=3000
ENV MCP_BACKEND_PORT=3001

EXPOSE 3000

CMD ["/bin/sh", "start.sh"]
