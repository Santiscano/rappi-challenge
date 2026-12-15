"""Dobles de prueba (canal y LLM falsos) para no llamar a servicios reales en los tests."""
from datetime import datetime
from typing import Any, List

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from rappi_challenge.modulo2_3_alertas_agente.tools.telegram import DeliveryResult

STORM = datetime(2024, 3, 28, 16)  # tormenta real del dataset


class FakeNotifier:
    """Canal falso: guarda los mensajes y responde ok o error según se configure."""

    def __init__(self, ok: bool = True):
        """`ok=False` simula que Telegram falló."""
        self.ok, self.sent = ok, []

    def send(self, text):
        """Registra el texto y devuelve el resultado configurado."""
        self.sent.append(text)
        return DeliveryResult(ok=self.ok, channel="telegram", detail="fake")


class FakeLLM(BaseChatModel):
    """Modelo de chat de LangChain falso: devuelve las respuestas en orden (texto o excepción) y
    guarda las conversaciones que recibió. Reporta 1500 tokens de entrada y 400 de salida por llamada."""

    responses: List[Any]
    calls: List[Any] = []
    model_name: str = ""     # si se define, se reporta en response_metadata (como hace Gemini)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        """Simula una llamada al LLM."""
        self.calls.append(messages)
        answer = self.responses[min(len(self.calls), len(self.responses)) - 1]
        if isinstance(answer, Exception):
            raise answer
        msg = AIMessage(content=answer, usage_metadata={"input_tokens": 1500, "output_tokens": 400,
                                                        "total_tokens": 1900},
                        response_metadata={"model_name": self.model_name} if self.model_name else {})
        return ChatResult(generations=[ChatGeneration(message=msg)])

    @property
    def _llm_type(self) -> str:
        """Identificador requerido por LangChain."""
        return "fake"


def make_settings(data_dir, **overrides):
    """Configuración de prueba SIN llaves reales y con una carpeta de datos temporal (no toca data/).
    Se usa `model_construct` a propósito: en producción las llaves son obligatorias (el validador
    falla sin ellas), pero los tests no deben depender del .env ni llamar a Gemini/Telegram."""
    from rappi_challenge.modulo2_3_alertas_agente.core.settings import AgentSettings
    values = dict(gemini_api_key="", telegram_bot_token="", telegram_chat_id="", scheduler_enabled=False,
                  data_dir=data_dir)
    values.update(overrides)
    return AgentSettings.model_construct(**values)
