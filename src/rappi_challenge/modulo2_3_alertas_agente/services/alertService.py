"""Caso de uso principal del agente: correr el motor (Módulo 2), redactar con el LLM y enviar a Telegram.
El flujo vive en el grafo de LangGraph (`tools/graph.py`); este archivo lo construye y lo ejecuta.
Lo usan por igual la API, el scheduler y el CLI (una sola implementación)."""
from __future__ import annotations

import logging
import threading
from dataclasses import asdict
from datetime import datetime
from functools import lru_cache
from typing import Optional

from ..core.settings import AgentSettings, get_agent_settings
from ..models.runReport import RunReport, StatusReport
from ..repositories.notificationLog import NotificationLog
from ..tools.composer import LLMWriter, build_writer
from ..tools.graph import build_agent_graph, build_compose_graph
from ..tools.telegram import Notifier, build_notifier
from .alertPipeline import AlertPipeline, get_pipeline

log = logging.getLogger(__name__)


class AlertService:
    """Fachada del agente: arma el grafo de LangGraph una vez y lo ejecuta en cada corrida.
    Las dependencias se pueden inyectar (tests) o se crean solas."""

    def __init__(self, settings: Optional[AgentSettings] = None, pipeline: Optional[AlertPipeline] = None,
                 writer: Optional[LLMWriter] = None, notifier: Optional[Notifier] = None):
        """Prepara motor, redactor, bitácora y los dos grafos (redacción + principal).
        `writer` / `notifier` fijos son para tests; si son None se eligen según la configuración
        (Gemini si hay API key; consola en dry-run y Telegram en envío real)."""
        self.settings = settings or get_agent_settings()
        self.pipeline = pipeline or get_pipeline()
        self.writer = writer if writer is not None else build_writer(self.settings)
        self.log = NotificationLog(self.pipeline.settings.db_path)
        self.compose_graph = build_compose_graph(self.writer, self.settings.llm_max_attempts,
                                                 self.settings.gemini_model)
        factory = ((lambda dry_run: notifier) if notifier
                   else (lambda dry_run: build_notifier(self.settings, dry_run)))
        self.graph = build_agent_graph(self.settings, self.pipeline, self.compose_graph, factory, self.log)
        self._lock = threading.Lock()  # API y scheduler podrían correr a la vez: una corrida a la vez

    def run_once(self, simulate_at: Optional[datetime] = None, dry_run: Optional[bool] = None) -> RunReport:
        """Una corrida completa = una ejecución del grafo principal. Traduce el estado final a RunReport."""
        dry_run = self.settings.dry_run if dry_run is None else dry_run
        with self._lock:
            state = self.graph.invoke({"simulate_at": simulate_at, "dry_run": dry_run})
        return self._report(state)

    @staticmethod
    def _report(state: dict) -> RunReport:
        """Convierte el estado final del grafo en el resumen serializable que devuelven API y CLI."""
        result = state.get("result")
        report = RunReport(status=StatusReport(state["status"]), detail=state.get("detail"))
        if result is not None:
            report.engine_time, report.source = result.now.isoformat(), result.source
            report.zones_suppressed = [a.zone for a in result.alerts if a.status == "SUPPRESSED"]
        if (msg := state.get("message")) is not None and "delivery" in state:
            report.zones_alerted = [a.zone for a in state["plan"].all]
            report.channel, report.composer = state["delivery"].channel, msg.engine
            report.llm_attempts, report.fallback_reason = msg.attempts, msg.fallback_reason
            report.cost_usd, report.message = msg.cost_usd, msg.text
        return report

    def mermaid(self) -> str:
        """Diagrama Mermaid del grafo principal con el subgrafo expandido (lo genera LangGraph)."""
        return self.graph.get_graph(xray=True).draw_mermaid()

    def send_test_message(self) -> dict:
        """Envía un mensaje corto a Telegram para comprobar que el bot y el chat_id funcionan."""
        notifier = build_notifier(self.settings, dry_run=False)
        res = notifier.send("✅ <b>Rappi · Motor de alertas</b>\nConexión con Telegram OK. "
                            "Aquí llegarán las alertas de lluvia por zona.")
        return asdict(res)


@lru_cache(maxsize=1)
def get_alert_service() -> AlertService:
    """Servicio compartido por API, scheduler y CLI (carga motor y grafos una sola vez)."""
    return AlertService()
