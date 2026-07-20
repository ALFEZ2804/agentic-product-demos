# Imagen para desplegar el AGENTE EN VIVO (pipecat + Playwright/Chromium) en Railway.
#
# Base oficial de Playwright: ya trae Chromium y las librerías de sistema que necesita
# (libnss3, libatk, libgbm...), así que el build no se descarga el navegador cada vez.
# El tag DEBE ir en paralelo con la versión del paquete `playwright` de requirements.txt
# (1.61.0): si no coinciden, Playwright busca unos binarios que no están en la imagen.
FROM mcr.microsoft.com/playwright/python:v1.61.0-noble

WORKDIR /app

# venv propio: la imagen es Ubuntu Noble y su Python de sistema está "externally managed"
# (PEP 668), así que un pip install directo puede abortar. El venv lo evita sin parches raros.
# PLAYWRIGHT_BROWSERS_PATH ya viene definido en la imagen y el venv lo respeta.
ENV PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH
RUN python3 -m venv $VIRTUAL_ENV

# Las dependencias primero: esta capa se cachea mientras requirements.txt no cambie
# (pipecat y sus extras son pesados; reinstalarlos en cada push es un build eterno).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Railway inyecta el puerto en $PORT.
# --host 0.0.0.0 es obligatorio: el runner de pipecat escucha en localhost por defecto y
# el contenedor no recibiría tráfico externo (fallo silencioso: build verde, 502 al entrar).
CMD ["sh", "-c", "python -m live.bot --host 0.0.0.0 --port ${PORT:-3000}"]
