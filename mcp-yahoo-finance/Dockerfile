FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY mcp_auth_middleware.py server.py api_server.py ./

RUN useradd --no-create-home --uid 10001 yahoo
USER yahoo

ENV PYTHONUNBUFFERED=1

EXPOSE 8019

CMD ["python", "api_server.py"]
