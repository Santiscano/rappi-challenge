"""Línea de comandos del motor (Módulo 2), script `rappi-alerts`. Imprime el reporte en consola, sin LLM ni Telegram.

    uv run rappi-alerts                          # forecast real de Open-Meteo, ahora mismo
    uv run rappi-alerts --simulate 2024-03-28T16 # repite la lluvia real de esa fecha-hora (demo)
    uv run rappi-alerts --no-store               # no registra en SQLite (no aplica anti-duplicados)
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from ..core.settings import get_agent_settings
from ..services.alertPipeline import AlertPipeline
from ..tools.formatter import format_report
from ..tools.weather import WeatherUnavailable


def setup_logging(log_dir: Path, verbose: bool, filename: str = "alerts.log") -> None:
    """Configura logs: siempre a data/<filename> (auditoría) y, con -v, también a pantalla."""
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(log_dir / filename, encoding="utf-8")]
    if verbose:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers, force=True)


def main() -> int:
    """Corre el motor una vez, imprime el reporte y marca como entregado lo impreso.
    Devuelve 0 si todo bien, 2 si no hubo datos de clima."""
    p = argparse.ArgumentParser(description="Motor de alertas tempranas por lluvia (Rappi Monterrey)")
    p.add_argument("--simulate", metavar="YYYY-MM-DDTHH", type=datetime.fromisoformat,
                   help="usar la precipitación histórica de esa hora como forecast")
    p.add_argument("--no-store", action="store_true", help="no guardar en SQLite ni deduplicar")
    p.add_argument("-v", "--verbose", action="store_true", help="mostrar logs detallados")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # consola de Windows (cp1252) no imprime emojis
        sys.stdout.reconfigure(encoding="utf-8")

    settings = get_agent_settings()
    setup_logging(settings.data_dir, args.verbose)
    try:
        pipeline = AlertPipeline(settings)
        result = pipeline.run(simulate_at=args.simulate, store=not args.no_store)
    except WeatherUnavailable as exc:
        logging.error("Sin datos de clima: %s", exc)
        print(f"⚠️  No se pudo obtener el forecast ({exc}). No se emiten alertas sin datos.", file=sys.stderr)
        return 2
    print(format_report(result.alerts, result.assessments, result.source, result.now))
    if not args.no_store:  # en el motor solo, la "entrega" es la consola
        pipeline.store.mark_delivered(a.id for a in result.to_send)
    return 0


if __name__ == "__main__":
    sys.exit(main())
