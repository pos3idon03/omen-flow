FROM python:3.12-slim

WORKDIR /app

RUN pip install --upgrade pip

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir . fastapi "uvicorn[standard]"

COPY mcp_auth_middleware.py .
COPY api_server.py .

ENV PYTHONUNBUFFERED=1
ENV FASTMCP_PORT=8022

EXPOSE 8022

CMD ["python", "api_server.py"]
