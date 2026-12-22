FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --upgrade pip
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY seccomp-sandbox.json .
COPY main.py .

# Kubernetes and OpenShift start it without root, as a user of group 0: let that group write here.
RUN chgrp -R 0 /app && chmod -R g=u /app

ENV PYTHONUNBUFFERED=1

EXPOSE 8005

CMD ["python", "main.py"]
