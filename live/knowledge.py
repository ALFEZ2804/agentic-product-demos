# Estado de conocimiento COMPARTIDO entre el bucle de voz y el bucle de exploración. Crece
# durante la llamada: cada sección descubierta se añade aquí, y `summary_for_llm()` produce el
# "lo que sé hasta ahora" que se inyecta en el contexto del LLM. Es la pieza que convierte
# "explorar" en "aprender en vivo": el agente narra desde el estado ACTUAL, más rico cada segundo.

from dataclasses import dataclass, field


@dataclass(slots=True)
class Section:
    label: str  # etiqueta del menú con la que se llegó
    title: str  # título percibido de la vista
    summary: str  # percepción compacta de la vista (to_prompt: tabla + campos + árbol), recortada
    ok: bool = True  # False si no se pudo capturar (hueco de cobertura, honesto)


@dataclass(slots=True)
class KnowledgeState:
    url: str | None = None
    app_name: str | None = None  # deducido de la landing/título
    landing: str | None = None  # contenido de la primera vista
    nav_labels: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    current: str | None = None  # etiqueta/título de la vista en pantalla ahora
    notes: list[str] = field(default_factory=list)

    def note_landing(self, url: str, title: str, content: str, nav: list[str]) -> None:
        self.url = url
        self.app_name = title or self.app_name
        self.landing = content
        self.nav_labels = nav
        self.current = title or "Home"

    def add_section(self, label: str, title: str, summary: str) -> None:
        # Dedup por etiqueta: no repetir una sección ya conocida.
        if any(s.label == label and s.ok for s in self.sections):
            self.current = title or label
            return
        # Si antes se marcó como hueco (mark_gap) y ahora sí se alcanzó, quita ese hueco para no
        # tener la misma etiqueta a la vez en "exploradas" y en "sin capturar".
        self.sections = [s for s in self.sections if not (s.label == label and not s.ok)]
        self.sections.append(Section(label=label, title=title, summary=summary))
        self.current = title or label

    def mark_gap(self, label: str, reason: str = "") -> None:
        if any(s.label == label for s in self.sections):
            return
        self.sections.append(Section(label=label, title="", summary=reason, ok=False))

    def coverage(self) -> str:
        ok = [s.label for s in self.sections if s.ok]
        return f"{len(ok)}/{len(self.nav_labels) or '?'} sections explored"

    # Resumen COMPACTO para inyectar en el contexto del LLM. Prioriza: qué es la app, qué
    # secciones hay, qué se ha visto ya (con su contenido) y qué queda por descubrir. Se acota
    # para no saturar la ventana de contexto (gestión de contexto = lo que evalúa Toni).
    # Recorta por líneas enteras: una fila partida ("- John Smith | john@exam") se lee como un dato
    # completo y acaba citada de memoria. Un árbol cortado, en cambio, es basura evidente.
    @staticmethod
    def _clip(text: str, limit: int) -> str:
        out: list[str] = []
        gastado = 0
        for line in text.split("\n"):
            if out and gastado + len(line) + 1 > limit:
                out.append("  […]")
                break
            out.append(line)
            gastado += len(line) + 1
        return "\n".join(out)

    # En inglés, por lo mismo que `ViewKnowledge.to_prompt`: es contexto del modelo, no texto
    # nuestro, y mezclarle idiomas le hace cambiar de idioma con el cliente.
    def summary_for_llm(self, *, max_sections: int = 8, per_section: int = 600) -> str:
        if not self.url:
            return "No URL has been opened yet. You know nothing about the product so far."
        lines = [f"URL: {self.url}"]
        if self.app_name:
            lines.append(f"Product (apparent): {self.app_name}")
        if self.landing:
            lines.append("Landing / first view:\n" + self._clip(self.landing, per_section))
        if self.nav_labels:
            lines.append("Menu detected: " + " | ".join(self.nav_labels))
        seen = [s for s in self.sections if s.ok]
        if seen:
            lines.append("Sections already explored:")
            for s in seen[:max_sections]:
                lines.append(f"- {s.title or s.label}:\n{self._clip(s.summary, per_section)}")
        gaps = [s.label for s in self.sections if not s.ok]
        if gaps:
            lines.append("Could not capture (do NOT invent their content): " + ", ".join(gaps))
        pending = [n for n in self.nav_labels if n not in {s.label for s in self.sections}]
        if pending:
            lines.append("Still undiscovered: " + ", ".join(pending))
        lines.append(f"Coverage: {self.coverage()}. Current view: {self.current or '—'}.")
        return "\n".join(lines)
