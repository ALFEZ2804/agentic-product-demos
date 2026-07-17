# Motor demo-pilot (portado a Python): dada una URL, RENDERIZA y explora la app, genera
# un guion de demo con Claude y lo ejecuta con Playwright. Estas funciones son las que
# consumirá el agente de voz (pipecat) como "cerebro" de la demo.

from .explorer import explore_app, serialize, render_html
from .planner import plan_demo
from .executor import run_demo

__all__ = ["explore_app", "serialize", "render_html", "plan_demo", "run_demo"]
