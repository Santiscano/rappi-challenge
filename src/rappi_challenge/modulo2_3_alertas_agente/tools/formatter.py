"""Presentación en consola (el Módulo 3 reemplaza esto por un mensaje LLM → Telegram)."""
from __future__ import annotations

from typing import List

from ..models.zoneAssessment import ZoneAssessment
from ..models.alert import Alert


def format_alert(a: Alert) -> str:
    """Texto de una alerta en el formato del caso (zona, lluvia, riesgo, acción, zonas secundarias)."""
    when = "ya está lloviendo" if a.hours_ahead == 0 else f"llega en ~{a.hours_ahead} h ({a.rain_start:%H:%M})"
    tag = {"NEW": "", "ESCALATION": "  [ESCALAMIENTO]"}.get(a.status, "")
    prep = "  (preparación: forecast a 3 h, menor certeza)" if a.is_preparation else ""
    deadline = "YA (inmediato)" if a.act_before <= a.created_at else f"antes de las {a.act_before:%H:%M}"
    action = (f"subir earnings de {a.earnings_from} a {a.earnings_to} MXN {deadline}"
              if a.earnings_to > a.earnings_from else "mantener earnings y monitorear")
    lines = [
        f"Zona: {a.zone}{tag}",
        f"Precipitación esperada: hasta {a.precip_mm} mm/hr, {when}",
        f"Riesgo: {a.risk.label} (ratio proyectado ~{a.projected_ratio} vs {a.base_ratio} normal a esa hora){prep}",
        f"Acción recomendada: {action}",
        f"Zonas secundarias a monitorear: {', '.join(a.secondary_zones) or 'ninguna'}",
    ]
    return "\n".join(lines)


def format_report(alerts: List[Alert], assessments: List[ZoneAssessment], source: str, now) -> str:
    """Reporte completo de consola: alertas nuevas, suprimidas y tabla de riesgo por zona."""
    out = [f"=== Motor de alertas · {now:%Y-%m-%d %H:%M} · fuente: {source} ===\n"]
    sent = [a for a in alerts if a.status != "SUPPRESSED"]
    suppressed = [a for a in alerts if a.status == "SUPPRESSED"]
    if sent:
        for a in sent:
            out.append(format_alert(a))
            out.append("-" * 70)
    else:
        out.append("✅ Sin alertas nuevas: ninguna zona con riesgo de saturación por lluvia en el horizonte.\n")
    if suppressed:
        out.append(f"🔕 Suprimidas por duplicado (ya alertadas en el cooldown): {', '.join(a.zone for a in suppressed)}\n")
    out.append(f"{'Zona':22s} {'mm/h':>9s} {'ratio proy.':>12s} {'riesgo':>8s}")
    for z in assessments:
        out.append(f"{z.zone:22s} {z.precip_mm:>9.1f} {z.projected_ratio:>12.2f} {z.risk.label:>8s}")
    out.append("(peor hora de cada zona en el horizonte. Sin lluvia, el riesgo es la presión normal de hora pico;"
               " el motor solo alerta con lluvia >= 1 mm/h)")
    return "\n".join(out)
