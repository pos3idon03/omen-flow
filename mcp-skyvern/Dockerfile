FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir \
    fastapi \
    "uvicorn[standard]" \
    httpx

COPY mcp_auth_middleware.py api_server.py ./
COPY tests/ tests/

EXPOSE 8028

CMD ["python", "api_server.py"]
