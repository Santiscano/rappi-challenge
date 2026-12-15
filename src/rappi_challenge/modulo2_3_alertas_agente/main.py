"""API FastAPI del sistema (motor M2 + agente M3) con el scheduler corriendo en segundo plano.

    uv run uvicorn main:app --reload        (desde la raíz del proyecto)
    uv run rappi-agent --serve
"""
import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .ports.api import router as alerts_router
from .ports.scheluder import AlertScheduler
from .services.alertService import AlertService, get_alert_service


def create_app(service: Optional[AlertService] = None, start_scheduler: Optional[bool] = None) -> FastAPI:
    """Fábrica de la app. `service` permite inyectar un servicio (tests); si es None se usa el compartido.
    `start_scheduler=None` respeta SCHEDULER_ENABLED del .env."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        """Al encender: carga motor y agente una sola vez y arranca el scheduler. Al apagar: lo detiene."""
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        svc = service or await asyncio.to_thread(get_alert_service)  # valida .env y carga datos una vez
        enabled = svc.settings.scheduler_enabled if start_scheduler is None else start_scheduler
        app.state.scheduler = AlertScheduler(svc, svc.settings.scheduler_interval_min) if enabled else None
        if app.state.scheduler is not None:
            app.state.scheduler.start()
        try:
            yield
        finally:
            if app.state.scheduler is not None:
                await asyncio.to_thread(app.state.scheduler.stop)

    app = FastAPI(
        title="Rappi · Alertas operacionales por lluvia",
        version="1.0.0",
        description="Motor de riesgo (Módulo 2) + agente LangGraph/Gemini → Telegram (Módulo 3).",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(alerts_router, prefix="/api")
    if service is not None:
        app.dependency_overrides[get_alert_service] = lambda: service
    return app


app = create_app()
