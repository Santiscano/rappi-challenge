from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List


from .alert import Alert
from .zoneAssessment import ZoneAssessment


@dataclass
class PipelineResult:
    """Resultado de una corrida del motor."""
    now: datetime
    source: str                         # "open-meteo" | "simulate"
    alerts: List[Alert]                 # todas, con status NEW / ESCALATION / SUPPRESSED
    assessments: List[ZoneAssessment]   # resumen de riesgo por zona (peor hora del horizonte)

    @property
    def to_send(self) -> List[Alert]:
        """Alertas que deben llegar al usuario (excluye las suprimidas por duplicado)."""
        return [a for a in self.alerts if a.status != "SUPPRESSED"]