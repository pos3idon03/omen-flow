FROM node:20-alpine

RUN npm install -g drawio-mcp-server

WORKDIR /app
COPY mcp-auth-proxy.js .
COPY start.sh .
RUN chmod +x start.sh

ENV MCP_PROXY_PORT=8018
ENV MCP_BACKEND_PORT=8019

EXPOSE 8018

CMD ["/bin/sh", "start.sh"]
