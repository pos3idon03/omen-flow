FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir "markitdown-mcp==0.0.1a9" "markitdown[pdf]" \
    fastapi "uvicorn[standard]" httpx

COPY mcp_auth_middleware.py .
COPY api_server.py .

ENV PYTHONUNBUFFERED=1

EXPOSE 8024

CMD ["python", "api_server.py"]
