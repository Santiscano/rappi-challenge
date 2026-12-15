"""Consolidación anti alert-fatigue: UNA corrida del motor = UN mensaje, aunque alerten 14 zonas.
Las zonas más graves van con detalle completo; el resto, en una línea cada una."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from ..models.alert import Alert, RiskLevel

TELEGRAM_MAX_CHARS = 4096
RISK_EMOJI = {RiskLevel.CRITICO: "🔴", RiskLevel.ALTO: "🟠", RiskLevel.MEDIO: "🟡", RiskLevel.BAJO: "🟢"}


@dataclass
class MessagePlan:
    """Qué zonas van en detalle y cuáles en resumen dentro del mensaje."""
    now: datetime
    detailed: List[Alert]
    others: List[Alert]

    @property
    def all(self) -> List[Alert]:
        """Todas las alertas del mensaje, en orden de gravedad."""
        return self.detailed + self.others


def plan_message(alerts: List[Alert], now: datetime, max_detailed: int = 3) -> MessagePlan:
    """Ordena por gravedad (riesgo y ratio proyectado) y separa las `max_detailed` peores."""
    ordered = sorted(alerts, key=lambda a: (-int(a.risk), -a.projected_ratio))
    return MessagePlan(now=now, detailed=ordered[:max_detailed], others=ordered[max_detailed:])


def action_deadline(a: Alert) -> str:
    """Texto de la hora límite para actuar: 'YA' si ya pasó, o 'antes de las HH:MM'."""
    if a.created_at and a.act_before <= a.created_at:
        return "YA"
    return f"antes de las {a.act_before:%H:%M}"


def history_line(a: Alert) -> Optional[str]:
    """Frase corta con lo que pasó en eventos históricos parecidos (None si no hay datos)."""
    h = a.history or {}
    sin, con = h.get("sin_incentivo"), h.get("con_incentivo")
    where = a.zone if h.get("alcance") == "zona" else "la ciudad"
    if sin and con:
        return (f"Lluvia similar en {where}: ratio {sin['ratio_promedio']} sin incentivo vs "
                f"{con['ratio_promedio']} con ~{con['earnings_promedio']:.0f} MXN")
    if sin:
        return f"Lluvia similar en {where}: ratio llegó a {sin['ratio_promedio']} sin incentivo"
    return None
