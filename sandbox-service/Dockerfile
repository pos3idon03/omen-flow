FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --upgrade pip
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY seccomp-sandbox.json .
COPY main.py .

ENV PYTHONUNBUFFERED=1

EXPOSE 8005

CMD ["python", "main.py"]
