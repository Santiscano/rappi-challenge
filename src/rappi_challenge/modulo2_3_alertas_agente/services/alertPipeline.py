"""Orquestación del motor (Módulo 2): une las piezas. Es la ÚNICA puerta de entrada que necesita el agente."""
from __future__ import annotations

import logging
from datetime import datetime
from functools import lru_cache
from typing import Optional
from zoneinfo import ZoneInfo

from ..core.engine import DecisionEngine
from ..core.settings import AgentSettings, get_agent_settings
from ..models.pipelineResult import PipelineResult
from ..repositories.alertStore import AlertStore
from ..tools import calibration
from ..tools.history import HistoricalAnalogs
from ..tools.weather import HistoricalReplayProvider, OpenMeteoProvider
from ..tools.zones import ZoneMap

log = logging.getLogger(__name__)


class AlertPipeline:
    """Carga UNA sola vez lo que no cambia entre corridas (calibración, polígonos, histórico) y
    expone `run()`. Así la API/scheduler no relee el Excel en cada ejecución."""

    def __init__(self, settings: Optional[AgentSettings] = None):
        """Prepara calibración, mapa de zonas, vecinos, análogos históricos y el motor de decisión.
        `settings` se inyecta en tests (p. ej. con otra carpeta de datos); si es None se usa la global."""
        self.settings = settings or get_agent_settings()
        self.calibration = calibration.load(self.settings)
        self.zone_map = ZoneMap.from_excel(self.settings.dataset_path)
        self.neighbors = {z: self.zone_map.neighbors(z, self.settings.neighbor_km) for z in self.zone_map.zones}
        self.engine = DecisionEngine(self.calibration, self.settings)
        self.analogs = HistoricalAnalogs(self.settings)
        self.store = AlertStore(self.settings.db_path)
        self._live_provider: Optional[OpenMeteoProvider] = None
        self._replay_provider: Optional[HistoricalReplayProvider] = None

    def _provider(self, simulate: bool):
        """Devuelve (creándolo la primera vez) el proveedor de clima: real (Open-Meteo) o histórico."""
        if simulate:
            self._replay_provider = self._replay_provider or HistoricalReplayProvider(self.settings)
            return self._replay_provider
        self._live_provider = self._live_provider or OpenMeteoProvider(self.zone_map, self.settings)
        return self._live_provider

    def local_now(self) -> datetime:
        """Hora actual en la zona horaria de la ciudad (sin tzinfo, igual que el dataset)."""
        return datetime.now(ZoneInfo(self.settings.timezone)).replace(tzinfo=None)

    def run(self, simulate_at: Optional[datetime] = None, store: bool = True) -> PipelineResult:
        """Ejecuta el motor completo: forecast → proyección → alertas → contexto histórico → dedup.
        `simulate_at` repite la lluvia real de esa fecha-hora. `store=False` no registra en SQLite.
        Puede lanzar WeatherUnavailable si no hay datos de clima (no se alerta a ciegas)."""
        now = simulate_at or self.local_now()
        source = "simulate" if simulate_at else "open-meteo"
        forecasts = self._provider(bool(simulate_at)).fetch(now) # llamado a la api open-mateo
        alerts, assessments = self.engine.evaluate(forecasts, now, self.neighbors)
        for a in alerts:
            a.history = self.analogs.lookup(a.zone, a.precip_mm, a.peak_hour)
        if store:
            self.store.apply_dedup(alerts, now, self.settings.cooldown_h, source)
        for a in alerts:
            log.info("Decisión %s | %s | ratio %.2f | %s→%s MXN | %s", a.zone, a.risk.label, a.projected_ratio,
                     a.earnings_from, a.earnings_to, a.status)
        return PipelineResult(now, source, alerts, assessments)


@lru_cache(maxsize=1)
def get_pipeline() -> AlertPipeline:
    """Pipeline compartido (singleton) para no recargar datos en cada llamada."""
    return AlertPipeline()


def run_pipeline(simulate_at: Optional[datetime] = None, store: bool = True) -> PipelineResult:
    """Atajo de una línea para correr el motor: `run_pipeline()` (en vivo) o
    `run_pipeline(simulate_at=datetime(2024, 3, 28, 16))` (demo con lluvia histórica)."""
    return get_pipeline().run(simulate_at=simulate_at, store=store)
