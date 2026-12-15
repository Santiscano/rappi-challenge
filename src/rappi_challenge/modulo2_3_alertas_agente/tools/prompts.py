"""Diseño del prompt. Principio: el LLM REDACTA, no DECIDE.
Todos los números (riesgo, earnings, horas) vienen calculados por el motor del Módulo 2; el LLM solo
los convierte en un mensaje que un Ops Manager en campo pueda leer en 10 segundos."""
from __future__ import annotations

import json
from typing import List

from ..models.alert import Alert

from .consolidate import MessagePlan, action_deadline, history_line

SYSTEM_PROMPT = """\
Eres el copiloto de Operaciones de Rappi en Monterrey. Escribes alertas de Telegram para un \
Operations Manager que está en campo, en plena operación, y tiene 10 segundos para leerlas y actuar.

Recibes un JSON con alertas YA calculadas por el motor de riesgo. Tu único trabajo es redactarlas.

REGLAS ESTRICTAS
1. Usa SOLO los números del JSON. Nunca inventes, redondees distinto ni recalcules cifras.
2. Español neutro, directo, en imperativo ("Sube", "Vigila"). Sin saludos, sin despedidas, sin relleno.
3. Formato HTML de Telegram: solo puedes usar <b> y <i>. Nada de Markdown, listas con guiones ni otros tags.
4. Cada zona de "zonas_detalle" usa EXACTAMENTE esta estructura de 5 líneas:
   {emoji} <b>{RIESGO} · {zona}</b>{etiqueta si escala o es preparación}
   🌧 {lluvia_mm} mm/h desde las {inicio_lluvia} ({cuando})
   👉 <b>Sube earnings {earnings_actual} → {earnings_recomendado} MXN {actuar}</b>
   📊 {una frase con el histórico: qué pasó sin incentivo vs con incentivo, usando sus números}
   👀 Vigila: {zonas_secundarias, o "sin zonas vecinas en riesgo"}
5. Si hay más de una zona, empieza con UNA línea de encabezado: "⛈ <b>Lluvia en Monterrey · N zonas en riesgo</b>"
   y deja una línea en blanco entre zonas.
6. Las zonas de "otras_zonas" van al final, bajo "<b>Otras zonas:</b>", una línea cada una:
   {emoji} {zona}: {earnings_actual} → {earnings_recomendado} MXN {actuar}
7. Si una alerta es "escalamiento", agrega " ⬆️ ESCALA" en su título. Si es "preparacion", agrega
   " <i>(preparación: pronóstico a 3 h)</i>".
8. Máximo 3500 caracteres. Devuelve SOLO el mensaje, sin explicaciones.
"""


def _alert_payload(a: Alert) -> dict:
    """Datos de una zona en el formato que espera el prompt (nombres en español, horas ya formateadas)."""
    return {
        "zona": a.zone,
        "riesgo": a.risk.label,
        "emoji": {"CRÍTICO": "🔴", "ALTO": "🟠", "MEDIO": "🟡"}.get(a.risk.label, "🟢"),
        "lluvia_mm": a.precip_mm,
        "inicio_lluvia": f"{a.rain_start:%H:%M}",
        "cuando": "ya está lloviendo" if a.hours_ahead == 0 else f"en ~{a.hours_ahead} h",
        "ratio_proyectado": a.projected_ratio,
        "ratio_normal_a_esa_hora": a.base_ratio,
        "earnings_actual": a.earnings_from,
        "earnings_recomendado": a.earnings_to,
        "actuar": action_deadline(a),
        "escalamiento": a.status == "ESCALATION",
        "preparacion": a.is_preparation,
        "zonas_secundarias": a.secondary_zones,
        "historico": history_line(a),
    }


def build_user_prompt(plan: MessagePlan) -> str:
    """JSON compacto que se envía como mensaje de usuario al LLM (alertas ya priorizadas)."""
    payload = {
        "hora_actual": f"{plan.now:%H:%M}",
        "total_zonas_en_riesgo": len(plan.all),
        "zonas_detalle": [_alert_payload(a) for a in plan.detailed],
        "otras_zonas": [_alert_payload(a) for a in plan.others],
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


def build_feedback(problems: List[str]) -> str:
    """Mensaje de corrección para el reintento: le dice al LLM exactamente qué falló en su borrador
    (lo genera `validate_message`) para que lo corrija sin cambiar el formato."""
    bullets = "\n".join(f"- {p}" for p in problems)
    return ("Tu mensaje fue RECHAZADO por la validación automática:\n" + bullets +
            "\nReescríbelo completo corrigiendo esos puntos. Usa exactamente las zonas y los montos del JSON "
            "original. Devuelve SOLO el mensaje.")
