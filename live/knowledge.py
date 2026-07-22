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
        return f"{len(ok)}/{len(self.nav_labels) or '?'} secciones exploradas"

    # Resumen COMPACTO para inyectar en el contexto del LLM. Prioriza: qué es la app, qué
    # secciones hay, qué se ha visto ya (con su contenido) y qué queda por descubrir. Se acota
    # para no saturar la ventana de contexto (gestión de contexto = lo que evalúa Toni).
    # Recorta por LÍNEAS ENTERAS. Con un corte por caracteres, el resumen acababa en cosas como
    # "  - John Smith | john@exam": una fila de tabla partida se lee como un dato completo y el
    # agente cita más tarde, de memoria y con aplomo, un correo que no existe. Un árbol de
    # accesibilidad cortado era basura evidente para el LLM; una fila cortada, no.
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

    def summary_for_llm(self, *, max_sections: int = 8, per_section: int = 600) -> str:
        if not self.url:
            return "Aún no se ha abierto ninguna URL. No sabes nada del producto todavía."
        lines = [f"URL: {self.url}"]
        if self.app_name:
            lines.append(f"Producto (aparente): {self.app_name}")
        if self.landing:
            lines.append("Landing / primera vista:\n" + self._clip(self.landing, per_section))
        if self.nav_labels:
            lines.append("Menú detectado: " + " | ".join(self.nav_labels))
        seen = [s for s in self.sections if s.ok]
        if seen:
            lines.append("Secciones ya exploradas:")
            for s in seen[:max_sections]:
                lines.append(f"- {s.title or s.label}:\n{self._clip(s.summary, per_section)}")
        gaps = [s.label for s in self.sections if not s.ok]
        if gaps:
            lines.append("Sin poder capturar (no inventes su contenido): " + ", ".join(gaps))
        pending = [n for n in self.nav_labels if n not in {s.label for s in self.sections}]
        if pending:
            lines.append("Aún por descubrir: " + ", ".join(pending))
        lines.append(f"Cobertura: {self.coverage()}. Vista actual: {self.current or '—'}.")
        return "\n".join(lines)
