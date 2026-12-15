from dataclasses import dataclass
from datetime import datetime
from typing import Optional


from .alert import RiskLevel


@dataclass
class ZoneAssessment:
    """Peor hora de cada zona dentro del horizonte (se usa para el resumen y las zonas secundarias)."""
    zone: str
    precip_mm: float
    projected_ratio: float
    risk: RiskLevel
    hour: Optional[datetime]