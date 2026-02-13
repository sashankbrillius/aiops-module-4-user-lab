FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY services/smartdine-api/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/smartdine-api/src /app/src

ENV PYTHONPATH=/app
EXPOSE 5101
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "5101"]
