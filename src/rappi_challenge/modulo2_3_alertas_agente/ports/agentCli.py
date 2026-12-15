"""Línea de comandos del agente (Módulo 3), script `rappi-agent`: motor → LLM → Telegram.

    uv run rappi-agent                                   # forecast real, envía a Telegram
    uv run rappi-agent --simulate 2024-03-28T16 --dry-run  # demo con lluvia histórica, solo en pantalla
    uv run rappi-agent --test-telegram                   # verifica el bot y el chat_id
    uv run rappi-agent --graph                           # diagrama Mermaid del grafo LangGraph
    uv run rappi-agent --serve [--port 8000]             # API FastAPI + scheduler
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from ..core.settings import get_agent_settings
from .cli import setup_logging


def main() -> int:
    """Punto de entrada del CLI. Devuelve 0 si la corrida terminó bien, 1 si falló."""
    p = argparse.ArgumentParser(description="Agente AI de alertas → Telegram (Rappi Monterrey)")
    p.add_argument("--simulate", metavar="YYYY-MM-DDTHH", type=datetime.fromisoformat,
                   help="repetir la lluvia histórica de esa hora como forecast")
    p.add_argument("--dry-run", action="store_true", help="mostrar el mensaje en pantalla, sin enviarlo")
    p.add_argument("--test-telegram", action="store_true", help="enviar un mensaje de prueba y salir")
    p.add_argument("--graph", action="store_true", help="imprimir el diagrama Mermaid del grafo LangGraph")
    p.add_argument("--serve", action="store_true", help="levantar la API FastAPI (con scheduler)")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("-v", "--verbose", action="store_true", help="mostrar logs detallados")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # consola de Windows (cp1252) no imprime emojis
        sys.stdout.reconfigure(encoding="utf-8")
    setup_logging(get_agent_settings().data_dir, args.verbose or args.serve, filename="agent.log")

    if args.serve:
        import uvicorn
        uvicorn.run("rappi_challenge.modulo2_3_alertas_agente.main:app", host="0.0.0.0", port=args.port)
        return 0

    from ..services.alertService import get_alert_service  # import diferido: carga el motor solo si se necesita
    service = get_alert_service()
    if args.graph:
        print(service.mermaid())
        return 0
    if args.test_telegram:
        res = service.send_test_message()
        print("✅ Mensaje de prueba enviado" if res["ok"] else f"❌ Falló: {res['detail']}")
        return 0 if res["ok"] else 1

    report = service.run_once(simulate_at=args.simulate, dry_run=args.dry_run or None)
    summary = {k: v for k, v in report.to_dict().items() if k != "message"}
    print("\nResultado:", json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0 if report.status in ("sent", "no_alerts") else 1


if __name__ == "__main__":
    sys.exit(main())
