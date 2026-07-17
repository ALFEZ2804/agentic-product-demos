// Lanzador del agente desde la terminal:
//   node demo.mjs <url>                  -> headless (sin ventana; saca capturas)
//   HEADLESS=false node demo.mjs <url>   -> abre una ventana visible y la verás moverse
import "dotenv/config";
import { runDemo } from "./src/executor.js";

const url = process.argv[2] || "https://mautic-demo-cbdg.onrender.com";
const headless = process.env.HEADLESS !== "false";

console.log(`▶ Demo sobre ${url}  (headless=${headless})\n`);
const { results } = await runDemo(url, {
  headless,
  shotDir: "/tmp/demo-shots",
  onStep: ({ i, step, ok, error }) =>
    console.log(`  ${ok ? "✓" : "✗"} ${String(i + 1).padStart(2)}. ${step.action_type} ${step.target || ""}${step.value ? " = " + step.value : ""}${error ? "  — " + error : ""}`),
});

const okN = results.filter((r) => r.ok).length;
console.log(`\nTerminada: ${okN}/${results.length} pasos OK. Capturas en /tmp/demo-shots/`);
process.exit(0);
