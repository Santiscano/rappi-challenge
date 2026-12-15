# Rappi AI Engineer Case — contexto del proyecto

Caso técnico: sistema proactivo de alertas por lluvia para 14 zonas de Monterrey.
`Ratio = órdenes / repartidores`: <0.5 sobre-oferta · 0.9–1.2 sano · >1.8 saturación.
Enunciado y datos en `data/` (`rappi_ai_engineer_case.docx`, `rappi_delivery_case_data.xlsx`).
Rúbrica: patrones 15, rigor 10, motor 15, sistema funcional 20, agente AI 15, arquitectura 15, docs 10.
La demo del Módulo 3 debe ser EN VIVO enviando un mensaje real a Telegram.

## Estado (2026-12-15)
- **Módulo 1** (hecho): `src/rappi_challenge/modulo1_diagnostico/` (`diagnostico.py`, notebook, `RESUMEN_HALLAZGOS.md`).
  Hallazgos clave: saturación en 12–14h y 19–21h; lluvia ≥1 mm/h → pedidos +22%, repartidores −24%;
  zonas vulnerables Santiago, Carretera Nacional, Santa Catarina, Apodaca-Huinalá; earnings solo sirve con presión de demanda.
- **Módulos 2+3** (unificados y funcionando): `src/rappi_challenge/modulo2_3_alertas_agente/`.
  Flujo: Open-Meteo → `DecisionEngine` → dedup SQLite → grafo LangGraph → Gemini (o plantilla) → Telegram.
- Pendiente: probar Gemini con éxito (último intento dio 503 de Google), probar envío real a Telegram,
  README con reproducción + costo por alerta, presentación. El tope de earnings (97 MXN = máx. histórico) se alcanza en casi todas las zonas en tormentas fuertes: preparar justificación.

## Arquitectura de `modulo2_3_alertas_agente`
- `core/settings.py`: `AgentSettings` (pydantic-settings, lee `.env` de la raíz). GEMINI_API_KEY, TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID son **obligatorias** (decisión del usuario). `core/engine.py`: reglas del motor.
- `models/`: dataclasses (Alert, RiskLevel, ZoneAssessment, PipelineResult, RunReport + `StatusReport` StrEnum...).
- `tools/`: calibration, zones, weather, history, formatter (M2); composer, consolidate, prompts, graph, telegram (M3).
- `repositories/`: alertStore (dedup + auditoría), notificationLog (mensajes enviados, tokens, costo).
- `services/`: alertPipeline (motor, `get_pipeline()`), alertService (agente, `get_alert_service()`).
- `ports/`: api (router FastAPI bajo `/api`), scheluder (hilo, `AlertScheduler`), cli (motor), agentCli (agente).
- `main.py`: `create_app()` + scheduler en lifespan. Raíz `main.py` reexporta `app`.
- Convención: las clases aceptan `settings` opcional; si es None usan `get_agent_settings()` (singleton).

## Comandos
- `uv run pytest` — tests (no usan .env ni red; `tests/fakes.py::make_settings` usa `model_construct`).
- `uv run rappi-alerts [--simulate 2024-03-28T16] [--no-store]` — solo motor, reporte en consola.
- `uv run rappi-agent --simulate 2024-03-28T16 --dry-run` — flujo completo sin enviar.
- `uv run rappi-agent --test-telegram` · `--graph` · `--serve`
- `uv run uvicorn main:app` — API (docs en /docs) + scheduler.
- `uv run python -m rappi_challenge.modulo2_3_alertas_agente.tools.calibration --backtest`

## Reglas de trabajo
- Responder en español. Python 3.14, gestor `uv` (no pip).
- Nunca enviar mensajes reales a Telegram ni gastar llamadas a Gemini sin permiso del usuario; preferir `--dry-run`.
- Todo umbral debe justificarse con datos del Módulo 1 / calibración, no valores arbitrarios.
