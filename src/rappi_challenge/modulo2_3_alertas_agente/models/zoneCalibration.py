from __future__ import annotations


from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class ZoneCalibration:
    """Parámetros históricos de una zona (salen de calibration.py)."""
    zone: str
    rain_beta: float                      # cambio en ln(repartidores) por mm/h (negativo)
    threshold_mm: float                   # mm/h a partir del cual la zona satura en hora pico
    base_ratio: Dict[int, float]          # ratio típico en seco por hora 0..23
    base_earnings: Dict[int, float]       # earnings típico por hora 0..23
