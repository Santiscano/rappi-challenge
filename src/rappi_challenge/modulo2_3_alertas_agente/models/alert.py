from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import List, Optional


class RiskLevel(IntEnum):
    """Nivel de riesgo. Es IntEnum para poder comparar niveles (ALTO > MEDIO) y detectar escalamientos."""
    BAJO = 1
    MEDIO = 2
    ALTO = 3
    CRITICO = 4

    @property
    def label(self) -> str:
        """Nombre legible del nivel (con tilde) para mostrar al usuario."""
        return {1: "BAJO", 2: "MEDIO", 3: "ALTO", 4: "CRÍTICO"}[self.value]



@dataclass
class Alert:
    """Una alerta de una zona: qué lluvia viene, qué riesgo implica y qué hacer (con números)."""
    zone: str
    risk: RiskLevel
    projected_ratio: float
    base_ratio: float
    precip_mm: float
    rain_start: datetime
    hours_ahead: int
    earnings_from: int
    earnings_to: int
    act_before: datetime
    peak_hour: int = 0                    # hora con el peor ratio proyectado (la usada para earnings)
    is_preparation: bool = False          # lluvia a 3h: menor confianza
    secondary_zones: List[str] = field(default_factory=list)
    status: str = "NEW"                   # NEW | ESCALATION | SUPPRESSED
    created_at: Optional[datetime] = None
    history: dict = field(default_factory=dict)   # eventos históricos parecidos (history.py)
    id: Optional[int] = None              # id en SQLite (se asigna al guardar)

    @property
    def event_key(self) -> str:
        """Identificador del evento: zona + hora de inicio de la lluvia."""
        return f"{self.zone}|{self.rain_start:%Y-%m-%dT%H}"

    def to_dict(self) -> dict:
        """Versión serializable a JSON (fechas en ISO, riesgo como texto). La usan SQLite y la API."""
        d = asdict(self)
        d["risk"] = self.risk.label
        for k in ("rain_start", "act_before", "created_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d