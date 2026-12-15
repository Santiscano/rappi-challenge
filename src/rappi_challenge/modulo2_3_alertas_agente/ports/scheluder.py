"""Ejecución automática: corre el agente cada N minutos en un hilo aparte.
Lo arranca la API al encender (`main.py`) o se puede correr solo con `uv run rappi-alerts-scheduler`."""
from __future__ import annotations

import argparse
import json
import logging
import threading
from datetime import datetime, timedelta
from typing import Optional

from ..core.settings import get_agent_settings
from ..services.alertService import AlertService, get_alert_service

logger = logging.getLogger(__name__)


class AlertScheduler:
    """Bucle periódico (hilo daemon) que llama a `AlertService.run_once()` con el forecast real.
    Un error en una corrida se registra en el log pero NO detiene el scheduler."""

    def __init__(self, service: Optional[AlertService] = None, interval_min: Optional[float] = None):
        """Guarda el servicio y el intervalo (por defecto `scheduler_interval_min`); no arranca nada todavía."""
        self._service = service
        minutes = interval_min if interval_min is not None else get_agent_settings().scheduler_interval_min
        if minutes <= 0:
            raise ValueError("El intervalo del scheduler debe ser mayor que cero")
        self.interval = timedelta(minutes=minutes)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_run: Optional[datetime] = None
        self.next_run: Optional[datetime] = None
        self.last_status: Optional[str] = None
        self.runs = 0

    @property
    def service(self) -> AlertService:
        """Servicio del agente (se crea la primera vez que se necesita, dentro del hilo)."""
        if self._service is None:
            self._service = get_alert_service()
        return self._service

    def start(self) -> None:
        """Arranca el bucle en segundo plano."""
        if self._thread is None:
            self._thread = threading.Thread(target=self.run_forever, name="alert-scheduler", daemon=True)
            self._thread.start()
            logger.info("Scheduler activo: cada %s", self.interval)

    def stop(self, timeout: Optional[float] = None) -> None:
        """Pide al bucle que termine y espera al hilo (si se arrancó con `start`)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def run_forever(self) -> None:
        """Corre el agente, registra el resultado y espera hasta la próxima ejecución (o hasta `stop`)."""
        while not self._stop.is_set():
            self.last_run = datetime.now()
            try:
                report = self.service.run_once()
            except Exception as exc:  # noqa: BLE001 — el scheduler nunca debe morir por una corrida
                logger.exception("Corrida automática falló")
                self.last_status = f"error: {exc}"
            else:
                self.last_status = str(report.status)
                logger.info("Corrida automática: %s", json.dumps(
                    {k: v for k, v in report.to_dict().items() if k != "message"}, ensure_ascii=False, default=str))
            self.runs += 1
            self.next_run = datetime.now() + self.interval
            if self._stop.wait(self.interval.total_seconds()):
                break

    def status(self) -> dict:
        """Estado para los endpoints /health y /scheduler."""
        fmt = lambda d: d.isoformat(timespec="seconds") if d else None  # noqa: E731
        return {"running": self._thread is not None and self._thread.is_alive(),
                "interval_min": self.interval.total_seconds() / 60, "runs": self.runs,
                "last_run": fmt(self.last_run), "last_status": self.last_status, "next_run": fmt(self.next_run)}


def run_scheduler(interval_min: Optional[float] = None, alert_service: Optional[AlertService] = None,
                  stop_event: Optional[threading.Event] = None) -> None:
    """Corre el scheduler en el hilo actual hasta que `stop_event` se active (o Ctrl+C)."""
    scheduler = AlertScheduler(alert_service, interval_min)
    if stop_event is not None:
        scheduler._stop = stop_event
    scheduler.run_forever()


def main() -> int:
    """CLI: `uv run rappi-alerts-scheduler [--interval-min N]`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Corre el agente de alertas de forma periódica.")
    parser.add_argument("--interval-min", type=float, default=None,
                        help="minutos entre corridas (por defecto SCHEDULER_INTERVAL_MIN del .env, 15)")
    args = parser.parse_args()
    try:
        run_scheduler(args.interval_min)
    except KeyboardInterrupt:
        logger.info("Scheduler detenido.")
    return 0
