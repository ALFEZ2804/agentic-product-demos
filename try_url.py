# Prueba rápida del motor sobre una URL: la renderiza, la explora POR CLIC y pide el plan
# a Claude. NO ejecuta la demo en el navegador; solo comprueba qué entiende el motor.
# Uso:  .venv/bin/python try_url.py [URL]
# Si existe auth_state.json, se usa para arrancar logueado (apps con login).

import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()  # carga ANTHROPIC_API_KEY (y demás) desde .env

from engine import explore_app, plan_demo  # noqa: E402  (tras load_dotenv a propósito)

URL = sys.argv[1] if len(sys.argv) > 1 else "https://mautic-demo-cbdg.onrender.com"
AUTH = "auth_state.json" if os.path.exists("auth_state.json") else None


async def main():
    print(f"Explorando (render + navegación por clic): {URL}")
    print(f"Sesión: {'auth_state.json' if AUTH else '(sin login)'}\n")
    explored = await explore_app(URL, headless=True, storage_state=AUTH)
    print(f"Menú detectado ({len(explored['nav_labels'])}): {explored['nav_labels']}")
    print(f"Vistas serializadas: {len(explored['pages'])}")
    print("--- primera vista (recorte de 700 chars) ---")
    print(explored["pages"][0][:700])
    print("\nPidiendo el plan a Claude...\n")

    plan = await plan_demo(explored["pages"], explored.get("shots"))
    print("app_name:   ", plan.get("app_name"))
    print("app_purpose:", plan.get("app_purpose"))
    print("\nSECCIONES:")
    for s in plan.get("sections", []):
        print(f"  - {s['name']}: {s['what_you_can_do']}")
    print("\nGUION DE DEMO:")
    for i, step in enumerate(plan.get("demo_script", []), 1):
        print(f"  {i}. [{step['action_type']}] {step['narration']}")
        print(f"       target={step['target']!r} value={step['value']!r}")
    print("\nconfidence_notes:", plan.get("confidence_notes"))


if __name__ == "__main__":
    asyncio.run(main())
