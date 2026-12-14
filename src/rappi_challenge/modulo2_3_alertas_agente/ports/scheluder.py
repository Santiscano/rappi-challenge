import argparse
import json
import logging
import threading

from ..services.alertService import AlertService


logger = logging.getLogger(__name__)


def run_scheduler(
    interval_seconds: float = 3600,
    alert_service: AlertService | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Corre el agente de alertas en un bucle, ejecutando `alert_service.run_once()` cada `interval_seconds` segundos."""
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be greater than zero")

    service = alert_service if alert_service is not None else AlertService()
    stop = stop_event if stop_event is not None else threading.Event()

    while not stop.is_set():
        report = service.run_once()
        logger.info("Alert run completed: %s", json.dumps(report.to_dict(), ensure_ascii=False))
        if stop.wait(interval_seconds):
            break


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Run the alert agent on a schedule.")
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=3600,
        help="Time between runs (default: 3600 seconds).",
    )
    args = parser.parse_args()

    try:
        run_scheduler(args.interval_seconds)
    except KeyboardInterrupt:
        logger.info("Alert scheduler stopped.")
    return 0