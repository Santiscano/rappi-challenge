"""Eventos históricos análogos: responde "¿qué pasó las otras veces que llovió así en esta zona?".
El Módulo 3 lo usa para que el mensaje diga qué se espera, basado en el dataset (no en intuición)."""
from __future__ import annotations

from typing import Optional

import pandas as pd

from .calibration import PEAK_HOURS
from ..core.settings import AgentSettings, get_agent_settings

BOOST_MXN = 75.0       # earnings considerado "incentivo activo" (Módulo 1, P5)
MM_TOLERANCE = 2.0     # lluvia "parecida" = ±2 mm/h


class HistoricalAnalogs:
    """Índice en memoria del histórico con lluvia, para buscar eventos parecidos por zona."""

    def __init__(self, settings: Optional[AgentSettings] = None, raw: Optional[pd.DataFrame] = None):
        """Carga RAW_DATA (o un DataFrame ya cargado) y se queda solo con las zona-horas con lluvia >= 1 mm."""
        settings = settings or get_agent_settings()
        df = raw if raw is not None else pd.read_excel(settings.dataset_path, sheet_name="RAW_DATA")
        df = df[df.PRECIPITATION_MM >= settings.min_rain_mm].copy()
        df["RATIO"] = df.ORDERS / df.CONNECTED_RT
        df["PEAK"] = df.HOUR.isin(PEAK_HOURS)
        df["BOOST"] = df.EARNINGS >= BOOST_MXN
        self.rain = df

    def lookup(self, zone: str, precip_mm: float, hour: int) -> dict:
        """Devuelve un resumen de los eventos históricos con lluvia similar (±2 mm) en la misma zona y
        el mismo tipo de hora (pico/valle). Separa qué pasó SIN incentivo vs CON incentivo (>=75 MXN).
        Si la zona no tiene análogos, amplía la búsqueda a toda la ciudad (scope='ciudad')."""
        similar = self.rain[(self.rain.PRECIPITATION_MM - precip_mm).abs() <= MM_TOLERANCE]
        same_type = similar[similar.PEAK == (hour in PEAK_HOURS)]
        scope, rows = "zona", same_type[same_type.ZONE == zone]
        if rows.empty:
            rows = similar[similar.ZONE == zone]
        if rows.empty:
            scope, rows = "ciudad", same_type if not same_type.empty else similar
        if rows.empty:
            return {"n_eventos": 0}

        def _summary(sub: pd.DataFrame) -> Optional[dict]:
            """Promedio/máximo del ratio real y earnings pagado en un subconjunto de eventos."""
            if sub.empty:
                return None
            return {"n": int(len(sub)), "ratio_promedio": round(float(sub.RATIO.mean()), 2),
                    "ratio_max": round(float(sub.RATIO.max()), 2),
                    "earnings_promedio": round(float(sub.EARNINGS.mean()), 1)}

        return {
            "alcance": scope,
            "n_eventos": int(len(rows)),
            "fechas": sorted(rows.DATE.astype(str).unique().tolist())[-3:],
            "sin_incentivo": _summary(rows[~rows.BOOST]),
            "con_incentivo": _summary(rows[rows.BOOST]),
        }
