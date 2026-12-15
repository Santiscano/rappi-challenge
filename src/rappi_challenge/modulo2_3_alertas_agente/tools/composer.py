"""Redacción del mensaje. Piezas que usa el grafo de LangGraph (`graph.py`):
- LLMWriter: Gemini vía LangChain (`ChatPromptTemplate | ChatGoogleGenerativeAI`) redacta a partir del JSON.
- validate_message: revisa que el texto del LLM no omita zonas ni invente montos.
- TemplateComposer: plantilla determinística (respaldo si no hay API key, si el LLM falla o si
  su texto no pasa la validación). El sistema SIEMPRE envía algo correcto."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import List, Optional, Protocol, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from .consolidate import RISK_EMOJI, TELEGRAM_MAX_CHARS, MessagePlan, action_deadline, history_line
from .prompts import SYSTEM_PROMPT
from ..core.settings import AgentSettings, get_agent_settings



@dataclass
class ComposedMessage:
    """Mensaje listo para enviar + metadatos de auditoría y costo."""
    text: str
    engine: str                      # "gemini-3.8-flash" | "plantilla"
    attempts: int = 0                # intentos del LLM (0 = no se usó)
    input_tokens: int = 0
    output_tokens: int = 0           # incluye tokens de razonamiento ("thinking")
    cost_usd: float = 0.0
    fallback_reason: Optional[str] = None


class MessageComposer(Protocol):
    """Interfaz común: cualquier clase con `compose(plan)` puede redactar mensajes."""

    def compose(self, plan: MessagePlan) -> ComposedMessage:
        """Convierte el plan de mensaje (alertas priorizadas) en texto para Telegram."""
        ...


class TemplateComposer:
    """Redacción sin LLM: mismo formato, 100% predecible y gratis."""

    def compose(self, plan: MessagePlan) -> ComposedMessage:
        """Arma el mensaje con plantilla fija (detalle para las peores zonas + una línea por el resto)."""
        blocks: List[str] = []
        if len(plan.all) > 1:
            blocks.append(f"⛈ <b>Lluvia en Monterrey · {len(plan.all)} zonas en riesgo</b>")
        for a in plan.detailed:
            tag = " ⬆️ ESCALA" if a.status == "ESCALATION" else ""
            tag += " <i>(preparación: pronóstico a 3 h)</i>" if a.is_preparation else ""
            when = "ya está lloviendo" if a.hours_ahead == 0 else f"en ~{a.hours_ahead} h"
            lines = [f"{RISK_EMOJI[a.risk]} <b>{a.risk.label} · {html.escape(a.zone)}</b>{tag}",
                     f"🌧 {a.precip_mm} mm/h desde las {a.rain_start:%H:%M} ({when})",
                     f"👉 <b>Sube earnings {a.earnings_from} → {a.earnings_to} MXN {action_deadline(a)}</b>"]
            if (h := history_line(a)):
                lines.append(f"📊 {html.escape(h)}")
            lines.append(f"👀 Vigila: {html.escape(', '.join(a.secondary_zones)) or 'sin zonas vecinas en riesgo'}")
            blocks.append("\n".join(lines))
        if plan.others:
            rest = [f"{RISK_EMOJI[a.risk]} {html.escape(a.zone)}: {a.earnings_from} → {a.earnings_to} MXN "
                    f"{action_deadline(a)}" for a in plan.others]
            blocks.append("<b>Otras zonas:</b>\n" + "\n".join(rest))
        text = "\n\n".join(blocks)
        return ComposedMessage(text=text[:TELEGRAM_MAX_CHARS], engine="plantilla")


def validate_message(text: str, plan: MessagePlan) -> List[str]:
    """Revisa que el texto del LLM sea seguro de enviar. Devuelve la lista de problemas (vacía = OK):
    cada zona y su "X → Y MXN" deben aparecer tal cual, sin números de earnings inventados,
    y el mensaje debe caber en Telegram."""
    problems = []
    if not text.strip():
        return ["mensaje vacío"]
    if len(text) > TELEGRAM_MAX_CHARS:
        problems.append(f"mensaje de {len(text)} caracteres (> {TELEGRAM_MAX_CHARS})")
    allowed = set()
    for a in plan.all:
        allowed |= {a.earnings_from, a.earnings_to}
        for key in ("sin_incentivo", "con_incentivo"):  # montos del histórico que sí vienen en el JSON
            if (a.history or {}).get(key):
                allowed.add(round(a.history[key]["earnings_promedio"]))
        if a.zone not in text:
            problems.append(f"falta la zona {a.zone}")
        if not re.search(rf"{a.earnings_from}\s*(→|->|a)\s*{a.earnings_to}", text):
            problems.append(f"falta '{a.earnings_from} → {a.earnings_to}' de {a.zone}")
    for found in re.findall(r"(\d+)\s*MXN", text):  # ningún monto en MXN fuera de los calculados
        if int(found) not in allowed:
            problems.append(f"monto inventado: {found} MXN")
    return problems


def sanitize_html(text: str) -> str:
    """Escapa todo el HTML excepto <b>, <i> (y sus cierres), que son los únicos que permite el prompt.
    Evita que Telegram rechace el mensaje por un tag mal formado."""
    escaped = html.escape(text, quote=False)
    return re.sub(r"&lt;(/?)(b|i)&gt;", r"<\1\2>", escaped)


@dataclass
class LLMDraft:
    """Respuesta cruda del LLM para un intento: texto (ya saneado), el AIMessage y su costo."""
    text: str
    ai_message: AIMessage
    input_tokens: int = 0
    output_tokens: int = 0           # incluye tokens de razonamiento ("thinking")
    cost_usd: float = 0.0
    model: str = ""                  # modelo que respondió (principal o respaldo)


class LLMWriter:
    """Redactor con LangChain: cadena `ChatPromptTemplate | ChatGoogleGenerativeAI` (LCEL).

    Solo REDACTA: no valida ni decide qué hacer si falla. Eso lo hace el grafo de LangGraph
    (`graph.py`), que reintenta con feedback o cae a la plantilla."""

    def __init__(self, settings: Optional[AgentSettings] = None, llm: Optional[BaseChatModel] = None):
        """`llm` permite inyectar un modelo falso en tests; si es None se crea ChatGoogleGenerativeAI."""
        self.settings = settings or get_agent_settings()
        self._llm = llm
        self._chain = None

    @property
    def llm(self):
        """Modelo de chat de LangChain para Gemini, creado la primera vez que se necesita.
        Si hay modelo de respaldo: `principal.with_fallbacks([respaldo])`. Ante un error del principal
        (503 alta demanda, 504, timeout) LangChain reintenta la MISMA conversación con el respaldo."""
        if self._llm is None:
            s = self.settings
            fallback = s.gemini_fallback_model.strip()
            # Con respaldo, el principal no reintenta: es mejor cambiar de modelo que insistir en uno saturado.
            primary = self._chat_model(s.gemini_model, s.gemini_timeout_s, retries=1 if fallback else 2)
            if fallback and fallback != s.gemini_model:
                self._llm = primary.with_fallbacks([self._chat_model(fallback, s.gemini_fallback_timeout_s, 2)])
            else:
                self._llm = primary
        return self._llm

    def _chat_model(self, model: str, timeout_s: float, retries: int) -> BaseChatModel:
        """Un ChatGoogleGenerativeAI con la configuración común del proyecto."""
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(
            model=model,
            api_key=self.settings.gemini_api_key,
            temperature=self.settings.gemini_temperature,       # baja: consistencia, no creatividad
            thinking_level=self.settings.gemini_thinking_level,  # razonamiento mínimo (más rápido y barato)
            max_output_tokens=2048,
            timeout=timeout_s,
            max_retries=retries,                                # intentos del propio SDK ante 5xx/429
        )

    def _prices(self, model: str) -> tuple[float, float]:
        """Precio (input, output) en USD por 1M tokens según el modelo que respondió."""
        s = self.settings
        if s.gemini_fallback_model and model.startswith(s.gemini_fallback_model):
            return s.gemini_fallback_price_input_per_m, s.gemini_fallback_price_output_per_m
        return s.gemini_price_input_per_m, s.gemini_price_output_per_m

    @property
    def chain(self):
        """Cadena LCEL: system prompt fijo + la conversación (payload del motor y, si hubo, el feedback)."""
        if self._chain is None:
            prompt = ChatPromptTemplate.from_messages([
                SystemMessage(content=SYSTEM_PROMPT),   # instancia de mensaje: sus {llaves} no se interpretan
                MessagesPlaceholder("messages"),
            ])
            self._chain = (prompt | self.llm).with_config(run_name="redactar_alerta")
        return self._chain

    def write(self, messages: Sequence[BaseMessage]) -> LLMDraft:
        """Invoca la cadena con la conversación actual y devuelve el texto saneado + tokens y costo.
        Lanza la excepción del SDK si falla (red, cuota, key inválida); el grafo decide qué hacer."""
        ai = self.chain.invoke({"messages": list(messages)})
        usage = ai.usage_metadata or {}
        tin, tout = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        model = (getattr(ai, "response_metadata", None) or {}).get("model_name") or ""  # "" = principal
        price_in, price_out = self._prices(model)
        cost = tin / 1e6 * price_in + tout / 1e6 * price_out
        return LLMDraft(text=sanitize_html(_text_of(ai).strip()), ai_message=ai, input_tokens=tin,
                        output_tokens=tout, cost_usd=round(cost, 6), model=model)


def _text_of(ai: AIMessage) -> str:
    """Texto de un AIMessage. Gemini puede devolver el contenido como lista de bloques (texto + razonamiento);
    se toman solo los bloques de texto."""
    if isinstance(ai.content, str):
        return ai.content
    return "".join(b.get("text", "") if isinstance(b, dict) and b.get("type") == "text" else
                   (b if isinstance(b, str) else "") for b in ai.content)


def build_writer(settings: Optional[AgentSettings] = None) -> Optional[LLMWriter]:
    """Redactor LLM si hay GEMINI_API_KEY; None significa "usar solo la plantilla"."""
    settings = settings or get_agent_settings()
    return LLMWriter(settings) if settings.llm_enabled else None
