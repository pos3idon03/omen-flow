FROM python:3.12-slim

WORKDIR /app

RUN pip install --upgrade pip

COPY pyproject.toml ./
COPY src ./src

RUN pip install --no-cache-dir . fastapi "uvicorn[standard]"

COPY mcp_auth_middleware.py .
COPY api_server.py .

RUN mkdir -p /workdir

ENV PYTHONUNBUFFERED=1
ENV EXCEL_MCP_WORKDIR=/workdir

EXPOSE 8023

CMD ["python", "api_server.py"]
