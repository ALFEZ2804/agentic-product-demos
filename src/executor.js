// Ejecutor: coge el guion que generó el planificador y lo REPRODUCE sobre el navegador
// real con Playwright, como lo haría una persona — clics reales, cursor visible.
//
// Reutiliza el Paso 1 (explorar + planificar) y luego ejecuta cada acción del guion.
// Tras cada paso saca una captura, para poder ver/depurar qué hizo.

import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";
import { exploreApp } from "./explorer.js";
import { planDemo } from "./planner.js";
import { CURSOR_SCRIPT, glideTo, placeCursor } from "./cursor.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Traduce una acción del guion a operaciones de Playwright sobre la página.
async function applyAction(page, step, origin, state) {
  const { action_type, target, value } = step;

  if (action_type === "navigate") {
    // Como una persona: clic en el enlace del menú, NO cambiando la URL a mano.
    const link = page.locator(`a[href$="${target}"]`).first();
    if (await link.count()) {
      await link.scrollIntoViewIfNeeded().catch(() => {});
      await glideTo(page, link, state);          // el ratón viaja hasta el menú
      await link.click({ timeout: 8000 }).catch(() => {});
      await sleep(2500);                          // espera la carga (Mautic navega por AJAX)
      await placeCursor(page, state);             // el ratón reaparece donde estaba, sin saltar
    } else {
      // Sin enlace de menú (p.ej. el formulario "nuevo"): de momento, atajo por URL.
      const dest = target.startsWith("http") ? target : origin + target;
      await page.goto(dest, { waitUntil: "domcontentloaded", timeout: 60000 });
      await sleep(800);
      await placeCursor(page, state);
    }
    return;
  }
  if (!target) return;

  const field = page.locator(`[name="${target}"]`).first();
  if (action_type === "type") {
    await field.scrollIntoViewIfNeeded().catch(() => {});
    await glideTo(page, field, state);
    await field.click({ timeout: 8000 });
    await field.fill("");
    await field.pressSequentially(String(value ?? ""), { delay: 60 }); // teclea visible
  } else if (action_type === "select") {
    // Pendiente (fase 2): los selects de Mautic son widgets JS y aún fallan aquí.
    await field.selectOption({ value: String(value ?? "") })
      .catch(async () => { await field.selectOption({ label: String(value ?? "") }); });
  } else if (action_type === "click") {
    const byRole = page.getByRole("button", { name: target, exact: false }).first();
    const loc = (await byRole.count()) ? byRole : page.getByText(target, { exact: false }).first();
    await loc.scrollIntoViewIfNeeded().catch(() => {});
    await glideTo(page, loc, state);
    await loc.click({ timeout: 8000 });
  }
}

// Ejecuta la demo completa sobre baseUrl. Devuelve el plan y el resultado por paso.
export async function runDemo(baseUrl, { headless = true, shotDir, onStep = () => {} } = {}) {
  const origin = new URL(baseUrl).origin;

  // 1. Reutiliza el Paso 1: explorar la app y generar el guion.
  const { pages } = await exploreApp(baseUrl);
  const plan = await planDemo(pages);

  // 2. Lanza el navegador y ejecuta el guion paso a paso.
  if (shotDir) await mkdir(shotDir, { recursive: true });
  const browser = await chromium.launch({ headless });
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.addInitScript(CURSOR_SCRIPT); // repinta el cursor en cada carga de página
  await page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60000 }); // única URL "a mano"
  await sleep(800);

  const state = { x: null, y: null }; // última posición del cursor (para que no salte)
  const results = [];
  for (let i = 0; i < plan.demo_script.length; i++) {
    const step = plan.demo_script[i];
    let ok = true, error = null;
    try {
      await applyAction(page, step, origin, state);
    } catch (e) {
      ok = false;
      error = (e.message || String(e)).split("\n")[0];
    }
    if (shotDir) {
      await page.screenshot({ path: `${shotDir}/step-${String(i + 1).padStart(2, "0")}.png` }).catch(() => {});
    }
    results.push({ i, step, ok, error });
    onStep({ i, step, ok, error });
    await sleep(1000); // pausa entre pasos para que se vea
  }

  await browser.close();
  return { plan, results };
}
