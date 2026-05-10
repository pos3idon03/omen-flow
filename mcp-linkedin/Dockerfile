FROM python:3.12-slim

WORKDIR /app

RUN pip install --upgrade pip

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir . fastapi "uvicorn[standard]"

COPY api_server.py .

RUN mkdir -p /data

ENV PYTHONUNBUFFERED=1

EXPOSE 8025

CMD ["python", "api_server.py"]
