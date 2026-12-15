from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True)
class ZoneHourForecast:
    """Lluvia pronosticada para una zona en una hora (agregada desde los puntos de la grilla)."""
    zone: str
    time: datetime            # hora local
    precip_mm: float          # promedio de los puntos de la zona → alimenta la proyección
    precip_max_mm: float      # máximo de los puntos (informativo)
    probability: float        # % probabilidad de precipitación (100 si no hay dato, p.ej. simulación)
