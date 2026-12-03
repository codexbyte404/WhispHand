# WhispHand hosted demo (WHISPHAND_MODE=demo) for Google Cloud Run.
# Core dependencies only: no hardware package is installed or imported. The Gemini key comes from Secret
# Manager at runtime as GEMINI_API_KEY and is never baked into the image.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WHISPHAND_MODE=demo \
    TOOL_MODE=simulated \
    BIND_HOST=0.0.0.0 \
    GEMINI_MODEL=gemini-3.5-flash-lite \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ backend/
COPY demo/ demo/

RUN useradd --create-home --uid 10001 whisp
USER whisp

EXPOSE 8080
# --no-server-header: no "Server: uvicorn" on the public surface (cloud-run-deployment check 10).
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT} --no-server-header --no-access-log"]
