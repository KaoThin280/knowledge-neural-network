FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
CMD ["uvicorn", "knn.interfaces.http.api_v1:app", "--host", "0.0.0.0", "--port", "8000", "--limit-concurrency", "64", "--timeout-keep-alive", "15", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"]
