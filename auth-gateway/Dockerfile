FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY main.py .

ARG JWT_EXPIRE_DAYS=7
ENV JWT_EXPIRE_DAYS=$JWT_EXPIRE_DAYS

# Kubernetes and OpenShift start it without root, as a user of group 0: let that group write here.
RUN mkdir -p /data/avatars && chgrp -R 0 /app /data && chmod -R g=u /app /data

ENV PYTHONUNBUFFERED=1

EXPOSE 8100

CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8100"]
