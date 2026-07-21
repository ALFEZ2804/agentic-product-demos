# Imagen para desplegar el AGENTE EN VIVO (pipecat + Playwright/Chromium) en Railway.
#
# Base oficial de Playwright: ya trae Chromium y las librerías de sistema que necesita
# (libnss3, libatk, libgbm...), así que el build no se descarga el navegador cada vez.
# El tag DEBE ir en paralelo con la versión del paquete `playwright` de requirements.txt
# (1.61.0): si no coinciden, Playwright busca unos binarios que no están en la imagen.
FROM mcr.microsoft.com/playwright/python:v1.61.0-noble

WORKDIR /app

ENV PYTHONUNBUFFERED=1

# Instalación al Python del sistema, como hace el Dockerfile de ejemplo de Playwright para esta
# misma imagen. Nada de venv: la imagen no trae python3-venv (`ensurepip is not available`) y
# aquí no hace falta aislar nada, el contenedor ya es el aislamiento.
# Las dependencias primero: esta capa se cachea mientras requirements.txt no cambie
# (pipecat y sus extras son pesados; reinstalarlos en cada push es un build eterno).
COPY requirements.txt .
RUN python3 -m pip install --no-cache-dir -r requirements.txt

COPY . .

# Railway inyecta el puerto en $PORT.
# --host 0.0.0.0 es obligatorio: el runner de pipecat escucha en localhost por defecto y
# el contenedor no recibiría tráfico externo (fallo silencioso: build verde, 502 al entrar).
# `exec`: sin él PID 1 es el `sh` y Python queda de hijo, así que el SIGTERM de un redeploy no
# le llega — no corre el `finally` que cierra el navegador y Chromium acaba muriendo de SIGKILL.
# `python3`, no `python`: en Ubuntu el alias corto puede no existir y daría un contenedor que
# revienta al arrancar con el build en verde.
CMD ["sh", "-c", "exec python3 -m live.bot --host 0.0.0.0 --port ${PORT:-3000}"]
