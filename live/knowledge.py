import asyncio
import re
from dataclasses import dataclass, field

# Solo enviar equivalencias conocidas, nunca texto libre de la página.
_MONEY = {"\u20ac": "euros", "\u00a3": "pounds", "$": "ambiguous symbol, do not assume USD"}


def _currency_hints(content: str) -> str:
    return "; ".join(
        f"{symbol} means {unit}"
        for symbol, unit in _MONEY.items()
        if re.search(rf"(?:{re.escape(symbol)}\s*\d|\d\s*{re.escape(symbol)})", content)
    )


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

    currency_hints: str = ""
    turn: int = 0
    voice_failed: bool = False
    active_section: str | None = None
    goal: str = ""
    last_action: tuple[str, str, str] | None = None
    stalled: int = 0
    steps: int = 0
    visitor_speaking: bool = False
    opening: bool = False
    inferring: bool = False
    narration: asyncio.Event | None = None

    def interrupt(self) -> None:
        if self.narration:
            self.narration.set()
            self.narration = None
        self.turn += 1
        self.visitor_speaking = True
        self.steps = self.stalled = 0
        self.last_action = None
        self.goal = ""

    def refresh(self, title: str, content: str) -> None:
        if self.active_section:
            self.add_section(self.active_section, title, content)
        elif self.url:
            self.currency_hints = _currency_hints(content)
            self.landing = content
            self.current = title or self.current

    def note_landing(self, url: str, title: str, content: str, nav: list[str]) -> None:
        self.currency_hints = _currency_hints(content)
        self.sections.clear()
        self.active_section = None
        self.url = url
        self.app_name = title or self.app_name
        self.landing = content
        self.nav_labels = nav
        self.current = title or "Home"

    def add_section(self, label: str, title: str, summary: str) -> None:
        self.currency_hints = _currency_hints(summary)
        self.active_section = label
        for section in self.sections:
            if section.label == label:
                section.title, section.summary, section.ok = title, summary, True
                self.current = title or label
                return
        self.sections.append(Section(label=label, title=title, summary=summary))
        self.current = title or label

    def mark_gap(self, label: str, reason: str = "") -> None:
        if any(s.label == label for s in self.sections):
            return
        self.sections.append(Section(label=label, title="", summary=reason, ok=False))

    def coverage(self) -> str:
        ok = [s.label for s in self.sections if s.ok]
        return f"{len(ok)}/{len(self.nav_labels) or '?'} sections explored"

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

    # Resumen compacto para el contexto del LLM: qué es la app, qué secciones hay, qué se ha visto
    # y qué queda. En inglés por lo mismo que `ViewKnowledge.to_prompt`: es contexto del modelo, y
    # mezclarle idiomas le hace cambiar de idioma con el cliente.
    def summary_for_llm(self, *, max_sections: int = 8, per_section: int = 600) -> str:
        if not self.url:
            return "No URL has been opened yet. You know nothing about the product so far."
        lines = [f"URL: {self.url}"]
        if self.goal:
            lines.append(f"Current task: {self.goal}")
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
