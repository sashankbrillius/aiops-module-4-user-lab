FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY services/ai-assistant/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/ai-assistant/src /app/src

ENV PYTHONPATH=/app
EXPOSE 7001
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "7001"]
