#!/usr/bin/env node
/**
 * Lightweight reverse-proxy that validates the x-mcp-api-key header before
 * forwarding requests to the real MCP server running on localhost.
 *
 * Environment variables:
 *   MCP_INTERNAL_API_KEY  – shared secret (if empty, auth is disabled)
 *   MCP_PROXY_PORT        – port this proxy listens on  (required)
 *   MCP_BACKEND_PORT      – port the real MCP server listens on (required)
 *
 * GET /health always returns 200 without auth (for orchestrator probes).
 */

const http = require("http");

const API_KEY = process.env.MCP_INTERNAL_API_KEY || "";
const PROXY_PORT = parseInt(process.env.MCP_PROXY_PORT, 10);
const BACKEND_PORT = parseInt(process.env.MCP_BACKEND_PORT, 10);

if (!PROXY_PORT || !BACKEND_PORT) {
  console.error("MCP_PROXY_PORT and MCP_BACKEND_PORT are required");
  process.exit(1);
}

const server = http.createServer((clientReq, clientRes) => {
  if (clientReq.method === "GET" && clientReq.url === "/health") {
    clientRes.writeHead(200, { "Content-Type": "application/json" });
    clientRes.end(JSON.stringify({ status: "ok" }));
    return;
  }

  if (API_KEY) {
    const token = clientReq.headers["x-mcp-api-key"] || "";
    if (token !== API_KEY) {
      clientRes.writeHead(403, { "Content-Type": "application/json" });
      clientRes.end(
        JSON.stringify({ detail: "Forbidden: invalid internal API key" })
      );
      return;
    }
  }

  const fwdHeaders = Object.assign({}, clientReq.headers, {
    host: `localhost:${BACKEND_PORT}`,
  });

  const proxyOpts = {
    hostname: "127.0.0.1",
    port: BACKEND_PORT,
    path: clientReq.url,
    method: clientReq.method,
    headers: fwdHeaders,
  };

  const proxyReq = http.request(proxyOpts, (proxyRes) => {
    clientRes.writeHead(proxyRes.statusCode, proxyRes.headers);
    proxyRes.pipe(clientRes, { end: true });
  });

  proxyReq.on("error", (err) => {
    console.error("Proxy error:", err.message);
    clientRes.writeHead(502, { "Content-Type": "application/json" });
    clientRes.end(JSON.stringify({ detail: "Backend unavailable" }));
  });

  clientReq.pipe(proxyReq, { end: true });
});

server.listen(PROXY_PORT, "0.0.0.0", () => {
  console.log(
    `MCP auth proxy listening on :${PROXY_PORT} -> 127.0.0.1:${BACKEND_PORT}`
  );
});
