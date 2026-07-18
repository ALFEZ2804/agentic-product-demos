// Dado el TEXTO de un ítem de menú que NO se ve (está dentro de un grupo plegable), lo
// busca en el DOM del menú aunque esté oculto y MARCA (data-demo-reveal) la cabecera
// visible de su grupo. NO clica: del clic real (con cursor humano) se encarga el Python,
// para que se vea el ratón desplegar el grupo. Genérico: <details>/aria-expanded y submenús.
// Se pasa a page.evaluate(_REVEAL_JS, label); por eso es una expresión: una función flecha.
(label) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const navs = [...document.querySelectorAll('nav, aside, [role=navigation]')];
  const roots = navs.length ? navs : [document.body];
  const visible = (el) => {
    try {
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none';
    } catch (e) { return false; }
  };
  document.querySelectorAll('[data-demo-reveal]').forEach((e) => e.removeAttribute('data-demo-reveal'));

  // Coincidencia TOLERANTE: texto exacto, o que empiece por el label (aguanta badges/
  // contadores tipo "Assets 3"). Mismo criterio (innerText||textContent) que el descubridor
  // de menú. Nos quedamos con el match más corto = la hoja, no un contenedor grande.
  const matches = (el) => {
    const t = norm(el.innerText || el.textContent);
    return t === label || (t.startsWith(label) && t.length - label.length <= 6);
  };
  let target = null, bestLen = Infinity;
  for (const root of roots) {
    for (const el of root.querySelectorAll('a,button,[role=button],[role=menuitem],[role=link],[role=tab]')) {
      if (matches(el)) {
        const l = norm(el.textContent).length;
        if (l < bestLen) { target = el; bestLen = l; }
      }
    }
    if (target) break;
  }
  if (!target) return false;
  if (visible(target)) return false;                // ya se ve: no hay grupo que desplegar

  // Sube por los ancestros buscando el TOGGLE que despliega el grupo del target.
  // Preferimos toggles INEQUÍVOCOS (aria-expanded / <summary> / aria-controls) por encima
  // de cabeceras genéricas o hermanos previos, que podrían ser OTRO enlace del menú (bug).
  const isToggle = (el) => el && el.matches && el.matches('[aria-expanded], summary, [aria-controls]');
  const mark = (el) => { el.setAttribute('data-demo-reveal', '1'); return true; };
  let node = target.parentElement, hops = 0, fallback = null;
  while (node && node !== document.body && hops < 6) {
    const strong = isToggle(node) ? node
      : node.querySelector(':scope > [aria-expanded], :scope > summary, :scope > [aria-controls]');
    if (strong && strong !== target && visible(strong)) return mark(strong);
    if (!fallback) {                                 // cabecera "débil": solo si no hay toggle claro
      const head = node.querySelector(':scope > a, :scope > button, :scope > [role=button]');
      const prev = node.previousElementSibling;
      if (head && head !== target && visible(head)) fallback = head;
      else if (prev && prev !== target && visible(prev) && prev.matches &&
               prev.matches('a, button, [role=button], summary, [aria-expanded], [aria-controls]')) fallback = prev;
    }
    node = node.parentElement; hops++;
  }
  return fallback ? mark(fallback) : false;
}
