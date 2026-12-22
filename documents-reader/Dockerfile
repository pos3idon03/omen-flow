FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .

RUN pip install --upgrade pip
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY main.py .

# Kubernetes and OpenShift start it without root, as a user of group 0: let that group write here.
RUN mkdir -p /app/data/shared /app/data/documents && chgrp -R 0 /app && chmod -R g=u /app

ENV PYTHONUNBUFFERED=1

EXPOSE 8030

CMD ["python", "main.py"]
