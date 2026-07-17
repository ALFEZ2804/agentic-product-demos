# Porting a Python + pipecat — plan de trabajo

## Objetivo
Agente de voz que, dada la URL de una web, se une a una videollamada, **aprende el
producto en tiempo real** y hace una demo en vivo navegándolo. Frontend embebido en
el propio navegador.

## Stack (validado con la oferta de Karumi)
La oferta de "AI/ML Applied Engineer" de Karumi nombra exactamente estas piezas, así
que vamos con ellas (alinea la prueba con su día a día):
- **Lenguaje:** Python (async / sistemas en tiempo real).
- **Voz:** pipecat. **STT Deepgram** · **TTS ElevenLabs** (Whisper como alternativa local).
- **Transporte de llamada:** Daily (evita montar tu propio WebRTC).
- **LLM:** Anthropic (Claude). La oferta acepta OpenAI / Anthropic / open-source.
- **Navegador:** Playwright (la oferta también menciona Puppeteer/Selenium).
- **Extras que ELLOS valoran y que podemos usar para destacar:** visión por computador
  para entender la UI (además del DOM) y frameworks de evaluación (calidad de voz /
  precisión del agente).

## Mapa Node → Python (motor demo-pilot)
| Node (actual)    | Python (nuevo)      | Notas |
|------------------|---------------------|-------|
| `src/explorer.js`| `engine/explorer.py`| serialización del DOM; cheerio → BeautifulSoup |
| `src/planner.js` | `engine/planner.py` | prompts + structured outputs (SDK anthropic Python) |
| `src/executor.js`| `engine/executor.py`| Playwright Node → Playwright Python (API casi igual) |
| `src/cursor.js`  | `engine/cursor.py`  | cursor human-like (capa "wow", opcional) |
| `server.js`      | `bot.py` + app      | la orquestación pasa a la pipeline de pipecat |

Los `.js` se quedan de referencia hasta terminar de portar; luego se borran.

## Fases (cada una deja algo funcionando)
1. **Voz:** agente pipecat mínimo (entra a la llamada, habla, barge-in). Sin producto aún.
2. **Cerebro:** enchufar explorer + planner → dada una URL sabe hablar del producto.
3. **Aprendizaje en vivo (el "Extra"):** exploración async + contexto que crece. Lo que puntúa.
4. **Navegador embebido:** CDP screencast → `<canvas>` en el front.
5. **Robustez + wow:** replanificar fallos, acciones seguras, cursor human-like.

## Edges para destacar (tomados de la oferta)
- **Multimodal:** pasar capturas al LLM (visión de Claude) para entender UI que el DOM
  no explica bien. Combina voz + visión + lenguaje, justo como describen su producto.
- **Mini-eval:** medir latencia voz-a-voz y aciertos del agente; queda de lujo en la crítica
  ("tengo una opinión de qué mejorar y lo demuestro con números").
