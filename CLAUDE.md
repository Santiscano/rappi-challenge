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
- **Gemini** (probado OK en dry-run): principal `gemini-3.6-flash` (~0.0016 USD/mensaje, ~43 s) con respaldo
  `gemini-3.5-flash-lite` vía `with_fallbacks` (~0.0005 USD/mensaje). Los Flash suelen dar 503/504 por saturación de Google;
  `gemini_timeout_s` viaja como header `X-Server-Timeout` (504 si se agota). Si ambos fallan, el subgrafo usa la plantilla.
- **Telegram**: envío real probado (llegó con plantilla). Antes de cada demo borrar `data/alerts.db`: el dedup (cooldown 3 h)
  no tiene límite superior y suprime horas simuladas ya enviadas (defecto aceptado, no corregir).
- **Documentos**: `modulo2_3_alertas_agente/JUSTIFICACION_MOTOR.md` (fórmulas, calibración, pruebas copiables),
  `modulo2_3_alertas_agente/ARQUITECTURA_QA.md` (grafo LangGraph, mensaje vs. enunciado, preguntas de arquitectura),
  `HORAS_DEMO.md` (raíz: horas pico/valle con y sin lluvia para simular).
- **Agentes** en `.claude/agents/`: `rappi-case-reviewer`, `rappi-demo-preflight`, `rappi-numbers-auditor`, `rappi-panel-coach`.
- Pendiente: README principal con reproducción + costo por alerta (hoy solo dice `uv run fastapi dev`), presentación.
  Brechas del mensaje vs. enunciado: falta el ratio proyectado de hoy y las vecinas en "Otras zonas"; bonus de resumen diario no hecho.
  El tope de earnings (97 MXN) se alcanza en ~6 zonas en tormentas fuertes (ej. 2024-03-28T19): justificación en JUSTIFICACION_MOTOR.md.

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
- `uv run rappi-agent --simulate 2024-03-28T16 --dry-run` — flujo completo sin enviar a Telegram (sí gasta Gemini).
- API: `POST /api/alerts/run?simulate=2024-03-28T19&dry_run=false` (query params, sin body).
- `uv run rappi-agent --test-telegram` · `--graph` · `--serve`
- `uv run uvicorn main:app` — API (docs en /docs) + scheduler.
- `uv run python -m rappi_challenge.modulo2_3_alertas_agente.tools.calibration --backtest`

## Reglas de trabajo
- Responder en español. Python 3.14, gestor `uv` (no pip).
- Nunca enviar mensajes reales a Telegram ni gastar llamadas a Gemini sin permiso del usuario. Ojo: `--dry-run` SÍ llama
  a Gemini (solo no envía); para no gastar nada usar `uv run pytest` o `rappi-alerts --no-store`.
- No cambiar código sin que el usuario lo pida: dar diagnóstico e instrucciones y ofrecer el cambio como pregunta.
- Todo umbral debe justificarse con datos del Módulo 1 / calibración, no valores arbitrarios.
