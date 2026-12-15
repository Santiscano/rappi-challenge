"""Endpoints HTTP del sistema. Documentación interactiva en http://localhost:8000/docs (prefijo /api)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from ..models.runReport import RunReport
from ..services.alertService import AlertService, get_alert_service
from ..tools.weather import WeatherUnavailable

router = APIRouter()
SIMULATE_HELP = "Fecha-hora histórica para repetir su lluvia como forecast, p. ej. 2024-03-28T16"


def _parse_simulate(value: Optional[str]) -> Optional[datetime]:
    """Convierte el parámetro ?simulate= a datetime; responde 422 si el formato no es válido."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, f"simulate inválido: '{value}'. Usa YYYY-MM-DDTHH, p. ej. 2024-03-28T16")


def _scheduler_status(request: Request) -> dict:
    """Estado del scheduler si la app lo arrancó; si no, lo indica."""
    scheduler = getattr(request.app.state, "scheduler", None)
    return scheduler.status() if scheduler is not None else {"running": False, "detail": "deshabilitado"}


@router.get("/health", tags=["sistema"])
def health(request: Request, service: AlertService = Depends(get_alert_service)) -> dict:
    """Estado del servicio: configuración (sin secretos) y scheduler."""
    return {"status": "ok", "config": service.settings.public_view(), "scheduler": _scheduler_status(request)}


@router.post("/alerts/run", tags=["alertas"], response_model=RunReport)
def run_alerts(simulate: Optional[str] = Query(None, description=SIMULATE_HELP),
               dry_run: bool = Query(False, description="true = no envía a Telegram, solo devuelve el mensaje"),
               service: AlertService = Depends(get_alert_service)) -> dict:
    """Ejecuta el motor ahora y envía el mensaje consolidado a Telegram (o solo lo devuelve en dry-run)."""
    return service.run_once(simulate_at=_parse_simulate(simulate), dry_run=dry_run).to_dict()


@router.get("/alerts", tags=["alertas"])
def list_alerts(limit: int = Query(50, ge=1, le=500), service: AlertService = Depends(get_alert_service)) -> list:
    """Historial de alertas decididas por el motor (incluye suprimidas y si fueron entregadas)."""
    return service.pipeline.store.list_alerts(limit)


@router.get("/notifications", tags=["alertas"])
def list_notifications(limit: int = Query(20, ge=1, le=200),
                       service: AlertService = Depends(get_alert_service)) -> list:
    """Mensajes enviados: texto, canal, si los escribió el LLM o la plantilla, tokens y costo."""
    return service.log.list(limit)


@router.get("/zones/risk", tags=["zonas"])
def zones_risk(simulate: Optional[str] = Query(None, description=SIMULATE_HELP),
               service: AlertService = Depends(get_alert_service)) -> dict:
    """Riesgo actual por zona (peor hora del horizonte) SIN enviar ni registrar nada."""
    try:
        result = service.pipeline.run(simulate_at=_parse_simulate(simulate), store=False)
    except WeatherUnavailable as exc:
        raise HTTPException(503, str(exc))
    return {"engine_time": result.now.isoformat(), "source": result.source,
            "zones": [{"zone": z.zone, "precip_mm": round(z.precip_mm, 1),
                       "projected_ratio": round(z.projected_ratio, 2), "risk": z.risk.label,
                       "worst_hour": z.hour.isoformat() if z.hour else None} for z in result.assessments]}


@router.post("/telegram/test", tags=["sistema"])
def telegram_test(service: AlertService = Depends(get_alert_service)) -> dict:
    """Envía un mensaje de prueba al chat configurado (verifica token y chat_id)."""
    try:
        return service.send_test_message()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))


@router.get("/agent/graph", tags=["sistema"], response_class=PlainTextResponse)
def agent_graph(service: AlertService = Depends(get_alert_service)) -> str:
    """Diagrama Mermaid del grafo de LangGraph (pégalo en https://mermaid.live para verlo)."""
    return service.mermaid()


@router.get("/scheduler", tags=["sistema"])
def scheduler_status(request: Request) -> dict:
    """Estado de las corridas automáticas (última, próxima, cuántas van)."""
    return _scheduler_status(request)
