FROM python:3.12-slim

WORKDIR /app/product2
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
WORKDIR /app

ENV PORT=8001
EXPOSE 8001

CMD ["sh", "-c", "uvicorn product2.api:app --host 0.0.0.0 --port ${PORT}"]
