"""Motor de decisión: lógica PURA (sin API, sin base de datos, sin archivos).
Recibe el forecast por zona + la calibración histórica y devuelve alertas. Por eso es fácil de testear
y de reutilizar en otra ciudad: solo cambia la calibración."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

from ..models.alert import Alert, RiskLevel
from ..models.zoneAssessment import ZoneAssessment
from ..models.zoneHourForecast import ZoneHourForecast
from ..tools.calibration import zone_calibrations
from .settings import AgentSettings, get_agent_settings


class DecisionEngine:
    """Aplica las 4 reglas del motor (umbral, anticipación, earnings, zonas secundarias) sobre un forecast."""
    def __init__(self, calibration: dict, settings: Optional[AgentSettings] = None):
        """Recibe la calibración histórica (y opcionalmente la configuración; no hace I/O)."""
        self.settings = settings or get_agent_settings()
        self.model = calibration["model"]
        self.zones = zone_calibrations(calibration)

    # ---------- 1) ¿Cuánto se deteriora el ratio con X mm? ----------
    def project_ratio(self, zone: str, hour: int, precip_mm: float) -> float:
        """Ratio órdenes/repartidor esperado en una zona y hora si caen `precip_mm` mm/h (con earnings típico)."""
        z = self.zones[zone]
        base = z.base_ratio[hour]
        if precip_mm <= 0:
            return base
        a, b = self.model["a_orders_rain"], self.model["b_orders_mm"]
        return base * math.exp(a + (b - z.rain_beta) * precip_mm)

    def risk_level(self, ratio: float) -> RiskLevel:
        """Traduce un ratio proyectado a nivel de riesgo (BAJO/MEDIO/ALTO/CRÍTICO) según los cortes de config."""
        for min_ratio, name in self.settings.risk_levels:
            if ratio >= min_ratio:
                return RiskLevel[name]
        return RiskLevel.BAJO

    # ---------- 3) ¿Cuánto subir earnings? ----------
    def recommend_earnings(self, zone: str, hour: int, projected_ratio: float) -> Tuple[int, int]:
        """De X (típico de esa zona-hora) a Y: los MXN que llevan el ratio proyectado al objetivo (1.2).
        Repartidores ∝ exp(γ·ΔMXN)  ⇒  ΔMXN = ln(ratio_proyectado / objetivo) / γ."""
        current = self.zones[zone].base_earnings[hour]
        if projected_ratio <= self.settings.target_ratio:
            return round(current), round(current)
        delta = math.log(projected_ratio / self.settings.target_ratio) / self.model["gamma_riders_mxn"]
        return round(current), round(min(self.settings.earnings_cap_mxn, current + delta))

    # ---------- evaluación completa ----------
    def evaluate(self, forecasts: Iterable[ZoneHourForecast], now: datetime,
                 neighbors: Dict[str, List[str]]) -> Tuple[List[Alert], List[ZoneAssessment]]:
        """Evalúa todas las zonas en el horizonte y devuelve (alertas, resumen por zona).
        Para cada zona toma la peor hora, aplica la regla de disparo, baja un nivel si la lluvia está a 3h,
        calcula earnings recomendado, hora límite para actuar y zonas vecinas en riesgo."""
        now_hour = now.replace(minute=0, second=0, microsecond=0)
        horizon_end = now_hour + timedelta(hours=self.settings.horizon_h)
        by_zone: Dict[str, List[ZoneHourForecast]] = defaultdict(list)
        for f in forecasts:
            if now_hour <= f.time <= horizon_end and f.zone in self.zones:
                by_zone[f.zone].append(f)

        assessments: Dict[str, ZoneAssessment] = {}
        candidates: Dict[str, dict] = {}
        for zone in self.zones:
            rows = sorted(by_zone.get(zone, []), key=lambda f: f.time)
            worst = ZoneAssessment(zone, 0.0, 0.0, RiskLevel.BAJO, None)
            qualifying = []
            for f in rows:
                ratio = self.project_ratio(zone, f.time.hour, f.precip_mm)
                if ratio > worst.projected_ratio:
                    worst = ZoneAssessment(zone, f.precip_mm, ratio, self.risk_level(ratio), f.time)
                # 2) regla de disparo: lluvia relevante + probabilidad suficiente + riesgo >= MEDIO
                if (f.precip_mm >= self.settings.min_rain_mm and f.probability >= self.settings.min_precip_probability
                        and self.risk_level(ratio) >= RiskLevel.MEDIO):
                    qualifying.append((f, ratio))
            assessments[zone] = worst
            if qualifying:
                candidates[zone] = {"rows": qualifying}

        alerts = []
        for zone, c in candidates.items():
            first_f, _ = c["rows"][0]
            peak_f, peak_ratio = max(c["rows"], key=lambda r: r[1])
            hours_ahead = int((first_f.time - now_hour).total_seconds() // 3600)
            risk = self.risk_level(peak_ratio)
            # 2) anticipación: si la lluvia recién aparece a 3h, menor confianza → baja un nivel
            is_prep = hours_ahead >= self.settings.horizon_h
            if is_prep:
                risk = RiskLevel(max(RiskLevel.BAJO, risk - 1))
                if risk < RiskLevel.MEDIO:
                    continue
            e_from, e_to = self.recommend_earnings(zone, peak_f.time.hour, peak_ratio)
            act_before = max(now, first_f.time - timedelta(minutes=self.settings.action_lead_min))
            # zonas vecinas (por polígono) que también entran en riesgo; máx. 3 para que el mensaje sea legible
            secondary = sorted(
                (n for n in neighbors.get(zone, []) if assessments[n].risk >= RiskLevel.MEDIO),
                key=lambda n: -assessments[n].projected_ratio)[:self.settings.max_secondary_zones]
            alerts.append(Alert(
                zone=zone, risk=risk, projected_ratio=round(peak_ratio, 2),
                base_ratio=round(self.zones[zone].base_ratio[peak_f.time.hour], 2),
                precip_mm=round(peak_f.precip_mm, 1), rain_start=first_f.time, hours_ahead=hours_ahead,
                earnings_from=e_from, earnings_to=e_to, act_before=act_before, peak_hour=peak_f.time.hour,
                is_preparation=is_prep, secondary_zones=secondary, created_at=now))
        alerts.sort(key=lambda a: (-a.risk, -a.projected_ratio))
        return alerts, sorted(assessments.values(), key=lambda a: -a.projected_ratio)
