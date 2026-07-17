# Imagen para desplegar la interfaz web en Railway (FastAPI + Playwright/Chromium).
FROM python:3.12-slim

WORKDIR /app

# Dependencias de Python (sin pipecat; solo lo que necesita la interfaz web).
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt

# Navegador Chromium para Playwright + sus dependencias de sistema.
RUN playwright install --with-deps chromium

COPY . .

# Railway inyecta el puerto en la variable $PORT.
CMD ["sh", "-c", "uvicorn web.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
