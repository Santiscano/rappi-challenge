from fakes import STORM, FakeNotifier, make_settings
from fastapi.testclient import TestClient

from rappi_challenge.modulo2_3_alertas_agente.main import create_app
from rappi_challenge.modulo2_3_alertas_agente.services.alertService import AlertService


def test_envio_exitoso_marca_entregado_y_luego_suprime(pipeline, agent_settings):
    """Tras un envío exitoso, la misma tormenta no se reenvía (anti-duplicados del motor)."""
    notifier = FakeNotifier(ok=True)
    service = AlertService(agent_settings, pipeline=pipeline, notifier=notifier)
    first = service.run_once(simulate_at=STORM)
    second = service.run_once(simulate_at=STORM)
    assert first.status == "sent" and len(first.zones_alerted) == 14
    assert second.status == "no_alerts" and len(second.zones_suppressed) == 14
    assert len(notifier.sent) == 1


def test_telegram_caido_no_marca_entregado(tmp_path, agent_settings):
    """Si Telegram falla, las alertas quedan pendientes y se reintentan en la siguiente corrida."""
    from rappi_challenge.modulo2_3_alertas_agente.services.alertPipeline import AlertPipeline
    pipe = AlertPipeline(make_settings(tmp_path))
    failing = AlertService(agent_settings, pipeline=pipe, notifier=FakeNotifier(ok=False))
    assert failing.run_once(simulate_at=STORM).status == "failed"
    retry = AlertService(agent_settings, pipeline=pipe, notifier=FakeNotifier(ok=True))
    assert retry.run_once(simulate_at=STORM).status == "sent"


def test_envio_real_sin_telegram_configurado_da_error_claro(tmp_path, agent_settings):
    """Pedir envío real sin token/chat_id devuelve config_error (no un traceback)."""
    from rappi_challenge.modulo2_3_alertas_agente.services.alertPipeline import AlertPipeline
    service = AlertService(agent_settings, pipeline=AlertPipeline(make_settings(tmp_path)))
    report = service.run_once(simulate_at=STORM, dry_run=False)
    assert report.status == "config_error" and "TELEGRAM_BOT_TOKEN" in report.detail


def test_api_endpoints(tmp_path, agent_settings):
    """La API responde en /health, /alerts/run (dry-run), /alerts, /notifications y /zones/risk."""
    from rappi_challenge.modulo2_3_alertas_agente.services.alertPipeline import AlertPipeline
    service = AlertService(agent_settings, pipeline=AlertPipeline(make_settings(tmp_path)))
    with TestClient(create_app(service=service, start_scheduler=False)) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        run = client.post("/api/alerts/run", params={"simulate": "2024-03-28T16", "dry_run": True}).json()
        assert run["status"] == "sent" and run["channel"] == "console" and "Santiago" in run["message"]
        assert len(client.get("/api/alerts").json()) == 14
        assert client.get("/api/notifications").json()[0]["composer"] == "plantilla"
        risk = client.get("/api/zones/risk", params={"simulate": "2024-03-28T16"}).json()
        assert risk["zones"][0]["zone"] == "Santiago"
        assert client.post("/api/alerts/run", params={"simulate": "ayer"}).status_code == 422
        mermaid = client.get("/api/agent/graph").text
        assert "correr_motor" in mermaid and "redactar_llm" in mermaid   # subgrafo expandido


def test_grafo_completo_con_llm(tmp_path, agent_settings):
    """Recorrido completo del grafo con un LLM (falso): motor → plan → Gemini → Telegram → auditoría."""
    from fakes import FakeLLM
    from rappi_challenge.modulo2_3_alertas_agente.services.alertPipeline import AlertPipeline

    from rappi_challenge.modulo2_3_alertas_agente.tools.composer import LLMWriter, TemplateComposer
    from rappi_challenge.modulo2_3_alertas_agente.tools.consolidate import plan_message
    pipe = AlertPipeline(make_settings(tmp_path))
    result = pipe.run(simulate_at=STORM, store=False)
    good = TemplateComposer().compose(plan_message(result.to_send, result.now, 3)).text
    notifier = FakeNotifier(ok=True)
    service = AlertService(agent_settings, pipeline=pipe, writer=LLMWriter(agent_settings, llm=FakeLLM(responses=[good])),
                           notifier=notifier)
    report = service.run_once(simulate_at=STORM)
    assert report.status == "sent" and report.composer == agent_settings.gemini_model and report.llm_attempts == 1
    assert service.log.list(1)[0]["cost_usd"] > 0 and notifier.sent == [good]
