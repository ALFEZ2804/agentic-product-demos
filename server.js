import "dotenv/config";
import express from "express";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { exploreApp } from "./src/explorer.js";
import { planDemo } from "./src/planner.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

if (!process.env.ANTHROPIC_API_KEY) {
  console.warn("⚠  ANTHROPIC_API_KEY no está definida — /api/plan fallará.");
}

const app = express();
app.use(express.json());
app.use(express.static(path.join(__dirname, "public"))); // front de presentación (pendiente)

// PASO 1 — dada una URL, explora la app y genera el guion de demo.
// (PASOS 2-5: ejecutar el guion con Playwright, streaming visual, voz + barge-in, robustez.)
app.get("/api/plan", async (req, res) => {
  const url = (req.query.url || "").toString();
  if (!url) return res.status(400).json({ error: "Falta el parámetro ?url=" });
  try {
    const { pages, targets } = await exploreApp(url);
    const plan = await planDemo(pages);
    res.json({ url, explored: targets, plan });
  } catch (e) {
    console.error("plan error:", e?.message || e);
    res.status(500).json({ error: "plan_failed", detail: e?.message });
  }
});

const PORT = process.env.PORT || 3000;
app.listen(PORT, () => {
  console.log(`▶ demo-pilot en http://localhost:${PORT}`);
  console.log(`  abre esa dirección en el navegador para usar el probador`);
});
