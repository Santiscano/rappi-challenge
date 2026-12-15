"""Orquestación del agente con LangGraph.

Dos grafos:

1. Subgrafo de REDACCIÓN (`build_compose_graph`): plan → texto listo para Telegram.
       redactar_llm ──► validar ──ok──► END
            ▲              │
            └─ feedback ◄──┤ (rechazado y quedan intentos: se le devuelven los errores al LLM)
                           └─ sin intentos / error ──► redactar_plantilla ──► END
   Si no hay GEMINI_API_KEY se va directo a `redactar_plantilla`.

2. Grafo PRINCIPAL (`build_agent_graph`): una corrida completa del agente.
       correr_motor ─► elegir_canal ─► planificar ─► redaccion (subgrafo) ─► enviar ─► registrar ─► END
   Las salidas tempranas (sin clima, sin alertas nuevas, Telegram sin configurar) van directo a END.

Cada nodo es una función pequeña que recibe el estado y devuelve SOLO las claves que cambia.
Ver el diagrama generado por el propio grafo: `uv run rappi-agent --graph` o GET /api/agent/graph.
"""
from __future__ import annotations

import logging
import operator
from datetime import datetime
from typing import Annotated, Callable, List, Optional, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from ..core.settings import AgentSettings
from ..models.alert import Alert
from ..models.pipelineResult import PipelineResult
from ..repositories.notificationLog import NotificationLog
from ..services.alertPipeline import AlertPipeline
from .composer import ComposedMessage, LLMWriter, TemplateComposer, validate_message
from .consolidate import MessagePlan, plan_message
from .prompts import build_feedback, build_user_prompt
from .telegram import DeliveryResult, Notifier
from .weather import WeatherUnavailable

log = logging.getLogger(__name__)


# ─────────────────────────────── 1. Subgrafo de redacción ───────────────────────────────

class ComposeState(TypedDict, total=False):
    """Estado del subgrafo de redacción. `plan` entra y `message` sale (claves compartidas con el
    grafo principal); el resto es interno."""
    plan: MessagePlan
    messages: Annotated[List[AnyMessage], add_messages]   # conversación con el LLM (se acumula)
    draft: str                                            # último texto del LLM
    model: str                                            # modelo que escribió el último borrador
    problems: List[str]                                   # errores de validación del último borrador
    llm_error: Optional[str]                              # excepción del SDK (red, cuota, key)
    attempts: int
    input_tokens: Annotated[int, operator.add]            # se suman entre intentos
    output_tokens: Annotated[int, operator.add]
    cost_usd: Annotated[float, operator.add]
    message: ComposedMessage                              # resultado final


def build_compose_graph(writer: Optional[LLMWriter], max_attempts: int = 2, model_name: str = "llm"):
    """Construye y compila el subgrafo de redacción.
    `writer=None` (sin API key) produce un grafo que siempre usa la plantilla."""
    template = TemplateComposer()

    def inicio(state: ComposeState) -> dict:
        """Arranca la conversación con el JSON del motor como primer mensaje del usuario."""
        return {"messages": [HumanMessage(content=build_user_prompt(state["plan"]))], "attempts": 0,
                "problems": [], "llm_error": None}

    def redactar_llm(state: ComposeState) -> dict:
        """Un intento de Gemini (LangChain). Guarda el borrador, su AIMessage y suma tokens/costo."""
        try:
            draft = writer.write(state["messages"])
        except Exception as exc:  # red, cuota, key inválida, timeout…
            log.warning("Gemini no disponible (%s): uso plantilla", exc)
            return {"llm_error": f"error LLM: {exc}"[:200], "attempts": state["attempts"] + 1}
        return {"draft": draft.text, "model": draft.model or model_name, "messages": [draft.ai_message],
                "attempts": state["attempts"] + 1,
                "input_tokens": draft.input_tokens, "output_tokens": draft.output_tokens,
                "cost_usd": draft.cost_usd}

    def validar(state: ComposeState) -> dict:
        """Compara el borrador contra el plan. Si pasa, lo deja como mensaje final; si no, prepara
        el feedback para el siguiente intento."""
        problems = validate_message(state["draft"], state["plan"])
        if not problems:
            return {"problems": [], "message": ComposedMessage(
                text=state["draft"], engine=state.get("model") or model_name, attempts=state["attempts"],
                input_tokens=state.get("input_tokens", 0), output_tokens=state.get("output_tokens", 0),
                cost_usd=round(state.get("cost_usd", 0.0), 6))}
        log.warning("Borrador %s del LLM rechazado: %s", state["attempts"], "; ".join(problems))
        return {"problems": problems, "messages": [HumanMessage(content=build_feedback(problems))]}

    def redactar_plantilla(state: ComposeState) -> dict:
        """Respaldo determinístico. Conserva tokens/costo gastados en intentos fallidos y el motivo."""
        msg = template.compose(state["plan"])
        reason = state.get("llm_error") or (
            "validación: " + "; ".join(state["problems"]) if state.get("problems") else None)
        msg.fallback_reason, msg.attempts = reason, state.get("attempts", 0)
        msg.input_tokens, msg.output_tokens = state.get("input_tokens", 0), state.get("output_tokens", 0)
        msg.cost_usd = round(state.get("cost_usd", 0.0), 6)
        return {"message": msg}

    def ruta_inicio(state: ComposeState) -> str:
        """Con LLM configurado se intenta redactar con Gemini; sin él, plantilla directa."""
        return "redactar_llm" if writer is not None else "redactar_plantilla"

    def ruta_tras_llm(state: ComposeState) -> str:
        """Si el SDK falló no tiene sentido validar: plantilla."""
        return "redactar_plantilla" if state.get("llm_error") else "validar"

    def ruta_tras_validar(state: ComposeState) -> str:
        """Aceptado → fin. Rechazado → reintento con feedback mientras queden intentos; luego plantilla."""
        if not state["problems"]:
            return END
        return "redactar_llm" if state["attempts"] < max_attempts else "redactar_plantilla"

    g = StateGraph(ComposeState)
    g.add_node("inicio", inicio)
    g.add_node("redactar_llm", redactar_llm)
    g.add_node("validar", validar)
    g.add_node("redactar_plantilla", redactar_plantilla)
    g.add_edge(START, "inicio")
    g.add_conditional_edges("inicio", ruta_inicio, ["redactar_llm", "redactar_plantilla"])
    g.add_conditional_edges("redactar_llm", ruta_tras_llm, ["validar", "redactar_plantilla"])
    g.add_conditional_edges("validar", ruta_tras_validar, ["redactar_llm", "redactar_plantilla", END])
    g.add_edge("redactar_plantilla", END)
    return g.compile(name="redaccion")


# ─────────────────────────────── 2. Grafo principal ───────────────────────────────

class AgentState(TypedDict, total=False):
    """Estado de una corrida completa. Entra `simulate_at`/`dry_run`; sale `status` + todo lo necesario
    para armar el RunReport."""
    simulate_at: Optional[datetime]
    dry_run: bool
    result: PipelineResult        # salida del Módulo 2
    to_send: List[Alert]          # alertas nuevas o escaladas (ya filtradas por anti-duplicados)
    notifier: Notifier            # Telegram o consola
    plan: MessagePlan             # compartida con el subgrafo (entrada)
    message: ComposedMessage      # compartida con el subgrafo (salida)
    delivery: DeliveryResult
    status: str                   # sent | no_alerts | failed | weather_unavailable | config_error
    detail: Optional[str]


def build_agent_graph(settings: AgentSettings, pipeline: AlertPipeline, compose_graph,
                      notifier_factory: Callable[[bool], Notifier], audit_log: NotificationLog):
    """Construye y compila el grafo principal. Las dependencias se inyectan (en tests se pasan falsas)."""

    def correr_motor(state: AgentState) -> dict:
        """Módulo 2: forecast + riesgo por zona + anti-duplicados (registra las decisiones en SQLite)."""
        try:
            result = pipeline.run(simulate_at=state.get("simulate_at"), store=True)
        except WeatherUnavailable as exc:
            log.error("Sin datos de clima: %s", exc)
            return {"status": "weather_unavailable", "detail": str(exc)}
        to_send = result.to_send
        return {"result": result, "to_send": to_send, "status": "running" if to_send else "no_alerts"}

    def elegir_canal(state: AgentState) -> dict:
        """Telegram en envío real, consola en dry-run. Si falta token/chat_id → config_error."""
        try:
            return {"notifier": notifier_factory(state.get("dry_run", False))}
        except RuntimeError as exc:
            return {"status": "config_error", "detail": str(exc)}

    def planificar(state: AgentState) -> dict:
        """Consolida todas las alertas en UN mensaje: las peores en detalle, el resto en una línea."""
        return {"plan": plan_message(state["to_send"], state["result"].now, settings.max_detailed_zones)}

    def enviar(state: AgentState) -> dict:
        """Entrega el texto por el canal elegido."""
        return {"delivery": state["notifier"].send(state["message"].text)}

    def registrar(state: AgentState) -> dict:
        """Marca como entregadas SOLO si llegaron (si no, se reintentan) y audita texto, tokens y costo."""
        delivery, msg, result, to_send = state["delivery"], state["message"], state["result"], state["to_send"]
        if delivery.ok and delivery.channel != "console":
            pipeline.store.mark_delivered(a.id for a in to_send)
        audit_log.record(engine_time=result.now, source=result.source, alert_ids=[a.id for a in to_send],
                         channel=delivery.channel, ok=delivery.ok, detail=delivery.detail, composer=msg.engine,
                         fallback=msg.fallback_reason, input_tokens=msg.input_tokens,
                         output_tokens=msg.output_tokens, cost_usd=msg.cost_usd, text=msg.text)
        log.info("Corrida %s: %s zonas → %s (%s, %s)", result.now, len(to_send), delivery.channel,
                 "ok" if delivery.ok else "falló", msg.engine)
        return {"status": "sent" if delivery.ok else "failed", "detail": delivery.detail}

    def continuar_si_ok(siguiente: str) -> Callable[[AgentState], str]:
        """Router común: si el nodo anterior dejó un estado terminal, termina; si no, sigue."""
        def ruta(state: AgentState) -> str:
            """Devuelve el siguiente nodo o END."""
            return siguiente if state.get("status") == "running" else END
        ruta.__name__ = f"ruta_a_{siguiente}"
        return ruta

    def ruta_tras_canal(state: AgentState) -> str:
        """config_error termina; si no, a planificar."""
        return END if state.get("status") == "config_error" else "planificar"

    g = StateGraph(AgentState)
    g.add_node("correr_motor", correr_motor)
    g.add_node("elegir_canal", elegir_canal)
    g.add_node("planificar", planificar)
    g.add_node("redaccion", compose_graph)   # subgrafo compilado como nodo (comparte `plan` y `message`)
    g.add_node("enviar", enviar)
    g.add_node("registrar", registrar)
    g.add_edge(START, "correr_motor")
    g.add_conditional_edges("correr_motor", continuar_si_ok("elegir_canal"), ["elegir_canal", END])
    g.add_conditional_edges("elegir_canal", ruta_tras_canal, ["planificar", END])
    g.add_edge("planificar", "redaccion")
    g.add_edge("redaccion", "enviar")
    g.add_edge("enviar", "registrar")
    g.add_edge("registrar", END)
    return g.compile(name="agente_alertas")
