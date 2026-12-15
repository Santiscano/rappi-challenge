"""Canales de entrega. Misma interfaz para Telegram real y para consola (dry-run / demo sin bot)."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Optional, Protocol

import httpx

log = logging.getLogger(__name__)
TELEGRAM_API = "https://api.telegram.org"


@dataclass
class DeliveryResult:
    """Resultado de un envío: si llegó, por qué canal y el detalle (id del mensaje o error)."""
    ok: bool
    channel: str
    detail: str = ""
    message_id: Optional[int] = None


class Notifier(Protocol):
    """Interfaz común: cualquier clase con `send(text)` puede entregar alertas."""

    def send(self, text: str) -> DeliveryResult:
        """Entrega el texto (HTML de Telegram) y devuelve si llegó."""
        ...


class ConsoleNotifier:
    """Imprime el mensaje en pantalla (modo dry-run). Útil para probar sin bot de Telegram."""

    def send(self, text: str) -> DeliveryResult:
        """Muestra el mensaje en consola como lo vería el Ops Manager (sin tags HTML)."""
        print("\n" + "─" * 60 + "\n📱 MENSAJE (dry-run, no enviado a Telegram)\n" + "─" * 60)
        print(re.sub(r"</?(b|i)>", "", text))
        print("─" * 60)
        return DeliveryResult(ok=True, channel="console", detail="dry-run")


class TelegramNotifier:
    """Envía mensajes con la Bot API de Telegram (sendMessage) con reintentos y manejo de rate-limit."""

    def __init__(self, token: str, chat_id: str, retries: int = 3, timeout_s: float = 10.0,
                 client: Optional[httpx.Client] = None):
        """`client` permite inyectar un cliente HTTP falso en tests."""
        self.url = f"{TELEGRAM_API}/bot{token}/sendMessage"
        self.chat_id = chat_id
        self.retries = retries
        self.client = client or httpx.Client(timeout=timeout_s)

    def send(self, text: str) -> DeliveryResult:
        """Envía con formato HTML. Reintenta ante errores de red/5xx, respeta `retry_after` en 429 y,
        si Telegram no puede interpretar el HTML, reenvía como texto plano para no perder la alerta."""
        payload = {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        last_error = ""
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.client.post(self.url, json=payload)
                data = resp.json()
                if data.get("ok"):
                    return DeliveryResult(ok=True, channel="telegram", detail="enviado",
                                          message_id=data["result"]["message_id"])
                last_error = data.get("description", resp.text)
                if resp.status_code == 429:  # rate limit: Telegram dice cuánto esperar
                    time.sleep(int(data.get("parameters", {}).get("retry_after", 1)))
                    continue
                if resp.status_code == 400 and "parse" in last_error.lower() and "parse_mode" in payload:
                    log.warning("Telegram no pudo leer el HTML (%s); reenviando como texto plano", last_error)
                    payload = {**payload, "text": re.sub(r"</?(b|i)>", "", text)}
                    payload.pop("parse_mode")
                    continue
                if resp.status_code < 500:  # 400/401/403: error de configuración, reintentar no sirve
                    break
            except httpx.HTTPError as exc:
                last_error = str(exc)
            if attempt < self.retries:
                time.sleep(2 ** (attempt - 1))
        log.error("Telegram falló: %s", last_error)
        return DeliveryResult(ok=False, channel="telegram", detail=last_error)


def build_notifier(settings, dry_run: bool) -> Notifier:
    """Elige el canal: consola si es dry-run, Telegram si está configurado.
    Si se pide envío real sin Telegram configurado, lanza un error claro."""
    if dry_run:
        return ConsoleNotifier()
    if not settings.telegram_enabled:
        raise RuntimeError("Telegram no está configurado: define TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en .env "
                           "(o usa dry-run).")
    return TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
