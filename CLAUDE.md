# demo-pilot — contexto del proyecto

Agente que, dada la URL de una app web tipo dashboard/CRM, la **explora**, entiende su
estructura y **genera + ejecuta una demo guiada por voz** con barge-in. Es el sucesor en
ambición de `karumi-voice-demo`: pasa de un guion FIJO escrito a mano a un guion DINÁMICO
generado sobre apps reales que el agente no conoce de antemano.

## Alcance (deliberadamente acotado)

- Objetivo: **"webs tipo Mautic"** — paneles de administración de software de negocio
  open-source (CRM, marketing automation, helpdesk, BI, ERP...), **accesibles**: sin login
  fuerte, sin anti-bot, sin ToS bloqueante. NO web arbitraria (eso sería un browser-agent
  genérico, frágil e inviable en vivo).
- Por qué funciona: esa familia comparte patrones (sidebar, vistas de lista/tabla,
  formularios CRUD, dropdowns) y es HTML estándar.
- URL de pruebas: `https://mautic-demo-cbdg.onrender.com` (Mautic, entra ya autenticada).

## Stack y decisiones de arquitectura

- **Backend:** Node + Express (ESM). Mantiene navegadores vivos → necesita proceso con
  estado, NO serverless. Deploy en Railway o VPS con Docker (no Vercel).
- **Cerebro:** Claude API (`@anthropic-ai/sdk`), `claude-opus-4-8`, adaptive thinking,
  structured outputs (`output_config.format`) para que el guion salga como JSON accionable.
- **Navegador:** Playwright **self-hosted** en Docker (imagen oficial `mcr.microsoft.com/playwright`,
  trae Chromium + libs). Decisión deliberada frente a plataforma en la nube (Browserbase):
  control total, sin coste por uso, valor de aprendizaje. El precio: montamos nosotros el
  streaming y la concurrencia.
- **Streaming visual:** CDP screencast (frames JPEG) → WebSocket → `<canvas>` en el front. (pendiente)
- **Concurrencia/multiusuario:** browser **contexts** (no un Chromium por usuario) + pool con
  límite de sesiones concurrentes. (pendiente)
- **Voz:** ElevenLabs TTS + Web Speech API (barge-in), a portar de `karumi-voice-demo`.

## Mapa de archivos

- `src/explorer.js` — descubre la navegación y serializa el DOM a una vista compacta. Genérico,
  no atado a ninguna app concreta.
- `src/planner.js` — Claude: vistas serializadas → mapa de la app + guion de demo accionable.
- `server.js` — orquestador Express. `/api/plan?url=...` (URL → guion).
- `public/` — front de presentación (pendiente: panel, transcript, visor del navegador, barge-in).

## Estado y plan

- **Paso 1 (HECHO):** explorar + planificar (`/api/plan`). Validado en un spike sobre Mautic:
  Claude identificó la app, mapeó secciones y generó un guion con selectores y valores REALES.
- **Paso 2:** Playwright — ejecutar el guion sobre la URL en el backend (sin voz, viendo capturas).
- **Paso 3:** streaming visual al front (CDP screencast por WebSocket).
- **Paso 4:** portar la voz (TTS + narración + barge-in) de `karumi-voice-demo`.
- **Paso 5:** loop de seguridad (replanificar acciones que fallan) + manejo de errores. El 80% del trabajo real.

## Notas / aprendizajes

- La **serialización es la palanca de calidad**: filtrar el ruido del DOM importa. En el spike
  un modal de ayuda metió columnas falsas y confundió a Claude hasta que se filtró.
- **Acciones seguras por defecto:** NUNCA enviar formularios, borrar datos ni mandar emails
  (son instancias compartidas/ajenas). Está fijado en el system prompt de `planner.js`.
- En los `<select>`, capturar el atributo **`value`** del `<option>` (no solo el texto visible),
  porque es lo que Playwright necesita para seleccionar de verdad.
