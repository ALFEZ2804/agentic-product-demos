// Explorador: descubre la navegación de una app web y serializa su DOM a una vista
// compacta que el planificador (Claude) pueda entender. GENÉRICO: no asume nada de
// ninguna app concreta, solo patrones HTML estándar.
//
// Nota: por ahora usa fetch (vale para apps renderizadas en servidor como Mautic).
// En el Paso 2 esto se sustituirá por Playwright para ver el DOM ya renderizado y
// poder navegar/interactuar en apps con más JavaScript.

import * as cheerio from "cheerio";

// Palabras que delatan rutas de administración/cuenta, no "lo que enseñarías en una demo".
// Heurística genérica (sirve para cualquier app, no solo Mautic).
const ADMIN_HINTS = [
  "logout", "login", "signout", "signin", "config", "setting", "admin", "sysinfo",
  "update", "plugin", "marketplace", "theme", "role", "webhook", "profile", "password",
  "account", "help", "support",
];

export async function fetchHtml(url) {
  const res = await fetch(url, { redirect: "follow" });
  if (!res.ok) throw new Error(`HTTP ${res.status} en ${url}`);
  return { html: await res.text(), finalUrl: res.url };
}

// "Clave de sección" = los dos primeros segmentos de la ruta. Agrupa /s/contacts y
// /s/contacts/123 bajo "/s/contacts"; en apps sin prefijo, /contacts -> "/contacts".
// Así no dependemos del prefijo concreto que use cada app (/s/, /app/, ninguno...).
function sectionKey(path) {
  const segs = path.split("/").filter(Boolean);
  return "/" + segs.slice(0, 2).join("/");
}

// Descubre rutas internas mirando TODOS los enlaces (como hacía el spike): es lo robusto.
// El ruido se controla después con el filtro admin y el dedupe por sección.
function discoverRoutes($, baseUrl) {
  const origin = new URL(baseUrl).origin;
  const seen = new Set();
  const routes = [];
  $("a[href]").each((_, a) => {
    const href = $(a).attr("href");
    if (!href) return;
    let abs;
    try { abs = new URL(href, baseUrl); } catch { return; }
    if (abs.origin !== origin) return;                       // solo mismo host
    const path = abs.pathname;
    if (path === "/" || seen.has(path)) return;
    if (ADMIN_HINTS.some((h) => path.toLowerCase().includes(h))) return;
    seen.add(path);
    routes.push(path);
  });
  return routes;
}

// Serializa una página a una vista de texto compacta: título, botones/acciones,
// campos de formulario (con el value real de los selects) y columnas de tabla.
export function serialize(html) {
  const $ = cheerio.load(html);
  const out = [];

  const title = ($("h1").first().text() || $("title").text() || "").replace(/\s+/g, " ").trim();
  if (title) out.push("TÍTULO: " + title);

  const btns = [];
  $("a.btn, button, [role=button]").each((_, b) => {
    const t = $(b).text().replace(/\s+/g, " ").trim();
    if (t && t.length <= 40) btns.push(t);
  });
  if (btns.length) out.push("BOTONES/ACCIONES: " + [...new Set(btns)].slice(0, 20).join(" | "));

  const fields = [];
  $("input[name], select[name], textarea[name]").each((_, el) => {
    const $el = $(el);
    const name = $el.attr("name");
    const type = $el.attr("type") || el.tagName;
    if (!name || type === "hidden") return;
    const id = $el.attr("id");
    let label = id ? $(`label[for="${id}"]`).text().replace(/\s+/g, " ").trim() : "";
    if (!label) label = $el.attr("placeholder") || "";
    // En selects capturamos texto Y value del option (Playwright selecciona por value).
    let opts = "";
    if (el.tagName === "select") {
      const options = $el.find("option").map((_, o) => {
        const txt = $(o).text().replace(/\s+/g, " ").trim();
        const val = $(o).attr("value") ?? "";
        return txt ? `${txt} (value=${val})` : "";
      }).get().filter(Boolean).slice(0, 6);
      opts = " opciones=[" + options.join(", ") + "]";
    }
    fields.push(`${label || "(sin etiqueta)"} [name=${name}, tipo=${type}]${opts}`);
  });
  if (fields.length) out.push("CAMPOS DE FORMULARIO:\n" + fields.slice(0, 35).join("\n"));

  const cols = $("table thead th").map((_, th) => $(th).text().replace(/\s+/g, " ").trim()).get().filter(Boolean);
  if (cols.length) out.push("COLUMNAS DE TABLA: " + cols.slice(0, 12).join(" | "));

  return out.join("\n\n");
}

// Explora una app desde su URL base: descubre la navegación, visita unas secciones
// representativas (+ un formulario de creación si lo encuentra) y devuelve las páginas
// serializadas listas para el planificador.
export async function exploreApp(baseUrl) {
  const { html: homeHtml, finalUrl } = await fetchHtml(baseUrl);
  const base = finalUrl || baseUrl;
  const origin = new URL(base).origin;
  const $ = cheerio.load(homeHtml);
  const routes = discoverRoutes($, base);

  // Elige 3 secciones de "negocio" (distintas por clave de sección, excluyendo el inicio)
  // y añade el formulario de creación de la primera ("/new").
  const seenKey = new Set();
  const picks = [];
  for (const r of routes) {
    const key = sectionKey(r);
    if (key.includes("dashboard") || seenKey.has(key)) continue;
    seenKey.add(key);
    picks.push(key);
    if (picks.length >= 3) break;
  }
  const targets = [...picks];
  if (picks[0]) targets.push(picks[0] + "/new");

  // La navegación completa (incluido el dashboard) va al mapa que ve Claude.
  const pages = [`PÁGINA: ${new URL(base).pathname} (inicio)\nNAVEGACIÓN:\n${routes.slice(0, 40).join("\n")}\n\n${serialize(homeHtml)}`];
  for (const t of targets) {
    try {
      const { html } = await fetchHtml(origin + t);
      pages.push(`PÁGINA: ${t}\n${serialize(html)}`);
    } catch {
      /* página no accesible (p.ej. /new que no existe): la omitimos */
    }
  }
  return { pages, targets, routes };
}
