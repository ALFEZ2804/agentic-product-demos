# Diagnóstico: corre el pipeline completo sobre una URL e imprime, paso a paso, qué se
# ejecuta (OK) y qué falla (con el motivo). Sirve para entender por qué no entra en una
# sección concreta.  Uso:  .venv/bin/python diag.py [URL]

import asyncio
import sys

from dotenv import load_dotenv

load_dotenv()

from engine.executor import run_demo  # noqa: E402

URL = sys.argv[1] if len(sys.argv) > 1 else "https://mautic-demo-cbdg.onrender.com"


async def main():
    res = await run_demo(URL, headless=True, shot_dir=None)
    print("APP:", res["plan"].get("app_name"))
    print(f"PASOS ({len(res['results'])}):")
    for r in res["results"]:
        s = r["step"]
        mark = "OK   " if r["ok"] else "FALLO"
        extra = r["error"] if r["error"] else (s.get("narration", "")[:70])
        print(f"  {mark} [{s['action_type']:8}] target={s['target']!r:24} | {extra}")


if __name__ == "__main__":
    asyncio.run(main())
