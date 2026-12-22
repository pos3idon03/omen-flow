FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 libglib2.0-0 libgl1 git \
    libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 libffi-dev libcairo2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .

RUN pip install --upgrade pip
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
# COPY tests ./tests
COPY main.py .
COPY governance-policy.yaml .

# Kubernetes and OpenShift start it without root, as a user of group 0: let that group write here.
RUN mkdir -p /app/data && chgrp -R 0 /app && chmod -R g=u /app

ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["python", "main.py"]
