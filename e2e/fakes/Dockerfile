FROM python:3.12-slim
WORKDIR /fakes
RUN pip install --no-cache-dir "mcp==1.30.0" "uvicorn==0.56.0"
COPY *.py *.mp4 ./
EXPOSE 9000
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9000", "--log-level", "warning"]
