# demo-pilot

Mete una URL de una app web tipo dashboard (CRM, marketing automation, BI...) y el agente
la **explora**, entiende su estructura y genera una **demo guiada** — que en su forma final
narrará por voz y ejecutará sobre un navegador real, con barge-in para preguntar.

Sucesor de `karumi-voice-demo`: de guion fijo a guion **dinámico** sobre apps reales.

## Estado actual: Paso 1 — explorar + planificar

```bash
npm install
cp .env.example .env   # añade tu ANTHROPIC_API_KEY
npm start
# en otra terminal:
curl "http://localhost:3000/api/plan?url=https://mautic-demo-cbdg.onrender.com"
```

Devuelve un JSON con el mapa de la app y un guion de demo accionable (pasos con narración +
acción: navigate / type / select / click).

## Próximos pasos

Ver el plan completo en `CLAUDE.md` → "Estado y plan". En resumen: Playwright para ejecutar el
guion (paso 2), streaming visual (paso 3), voz + barge-in (paso 4), robustez (paso 5).
