from fakes import FakeLLM

from rappi_challenge.modulo2_3_alertas_agente.tools.composer import LLMWriter, TemplateComposer, sanitize_html, validate_message
from rappi_challenge.modulo2_3_alertas_agente.tools.consolidate import TELEGRAM_MAX_CHARS
from rappi_challenge.modulo2_3_alertas_agente.tools.graph import build_compose_graph


def _compose(storm_plan, agent_settings, responses):
    """Corre el subgrafo de redacción de LangGraph con un LLM falso; devuelve (mensaje, llm)."""
    llm = FakeLLM(responses=responses)
    graph = build_compose_graph(LLMWriter(agent_settings, llm=llm), max_attempts=2, model_name="gemini-test")
    return graph.invoke({"plan": storm_plan})["message"], llm


def test_plantilla_consolidada_cabe_en_telegram(storm_plan):
    """14 zonas → un solo mensaje, con cada zona y su acción, bajo el límite de Telegram."""
    msg = TemplateComposer().compose(storm_plan)
    assert len(msg.text) <= TELEGRAM_MAX_CHARS
    assert "14 zonas en riesgo" in msg.text
    assert validate_message(msg.text, storm_plan) == []


def test_validacion_rechaza_montos_inventados(storm_plan):
    """Si el LLM cambia un número de earnings, el mensaje se rechaza."""
    good = TemplateComposer().compose(storm_plan).text
    a = storm_plan.detailed[0]
    bad = good.replace(f"{a.earnings_from} → {a.earnings_to}", f"{a.earnings_from} → 150")
    problems = validate_message(bad, storm_plan)
    assert any("150" in p for p in problems)


def test_llm_valido_se_usa_y_calcula_costo(storm_plan, agent_settings):
    """Borrador válido al primer intento: se usa el texto del LLM y se calcula su costo."""
    good = TemplateComposer().compose(storm_plan).text  # texto válido como si lo hubiera escrito el LLM
    msg, llm = _compose(storm_plan, agent_settings, [good])
    assert msg.engine == "gemini-test" and msg.fallback_reason is None and msg.attempts == 1
    assert msg.cost_usd == round(1500 / 1e6 * 0.75 + 400 / 1e6 * 3.75, 6)
    assert len(llm.calls) == 1


def test_llm_corrige_con_feedback(storm_plan, agent_settings):
    """Ciclo del grafo: 1er borrador inventa un monto → se le devuelve el error → 2º borrador válido."""
    good = TemplateComposer().compose(storm_plan).text
    msg, llm = _compose(storm_plan, agent_settings, ["Sube earnings a 150 MXN", good])
    assert msg.engine == "gemini-test" and msg.attempts == 2
    assert msg.input_tokens == 3000  # se suman los dos intentos
    feedback = llm.calls[1][-1].content   # último mensaje que recibió el LLM en el 2º intento
    assert "RECHAZADO" in feedback and "150 MXN" in feedback


def test_llm_alucinado_dos_veces_usa_plantilla(storm_plan, agent_settings):
    """Si tras los intentos sigue inventando cifras, se descarta y se envía la plantilla."""
    msg, llm = _compose(storm_plan, agent_settings, ["Llueve, sube earnings a 120 MXN"])
    assert msg.engine == "plantilla" and msg.fallback_reason.startswith("validación")
    assert len(llm.calls) == 2 and msg.cost_usd > 0   # el costo de los intentos queda auditado


def test_llm_caido_usa_plantilla(storm_plan, agent_settings):
    """Si el API de Gemini falla, se envía la plantilla sin reintentar (nunca se pierde la alerta)."""
    msg, llm = _compose(storm_plan, agent_settings, [TimeoutError("timeout")])
    assert msg.engine == "plantilla" and "timeout" in msg.fallback_reason
    assert len(llm.calls) == 1


def test_modelo_principal_saturado_usa_respaldo(storm_plan, agent_settings):
    """503 del principal → LangChain repite la conversación con el modelo de respaldo; el mensaje queda
    atribuido al respaldo y el costo se calcula con SU tarifa (no se cae a la plantilla)."""
    good = TemplateComposer().compose(storm_plan).text
    primary = FakeLLM(responses=[RuntimeError("503 UNAVAILABLE high demand")])
    backup = FakeLLM(responses=[good], model_name=agent_settings.gemini_fallback_model)
    writer = LLMWriter(agent_settings, llm=primary.with_fallbacks([backup]))
    msg = build_compose_graph(writer, max_attempts=2, model_name="gemini-test").invoke({"plan": storm_plan})["message"]
    assert msg.engine == agent_settings.gemini_fallback_model and msg.fallback_reason is None
    assert msg.cost_usd == round(1500 / 1e6 * 0.30 + 400 / 1e6 * 2.50, 6)
    assert len(primary.calls) == 1 and len(backup.calls) == 1


def test_writer_arma_principal_con_respaldo(tmp_path):
    """Con modelo de respaldo configurado, el LLM es `principal.with_fallbacks([respaldo])`; sin él, solo
    el principal. Solo construye los clientes: no llama a la red."""
    from fakes import make_settings
    s = make_settings(tmp_path, gemini_api_key="x")
    with_backup = LLMWriter(s).llm
    assert [m.model for m in [with_backup.runnable, *with_backup.fallbacks]] == [s.gemini_model, s.gemini_fallback_model]
    assert with_backup.runnable.max_retries == 1   # no insiste en el principal saturado
    alone = LLMWriter(make_settings(tmp_path, gemini_api_key="x", gemini_fallback_model="")).llm
    assert not hasattr(alone, "fallbacks") and alone.max_retries == 2


def test_sin_api_key_va_directo_a_plantilla(storm_plan):
    """Sin LLM configurado el subgrafo salta directo a la plantilla, sin motivo de fallback."""
    msg = build_compose_graph(None).invoke({"plan": storm_plan})["message"]
    assert msg.engine == "plantilla" and msg.fallback_reason is None and msg.attempts == 0


def test_sanitize_html_solo_permite_b_e_i():
    """Solo sobreviven <b> e <i>; cualquier otro tag se escapa para que Telegram no lo rechace."""
    assert sanitize_html("<b>ok</b> <script>x</script> 1 < 2") == "<b>ok</b> &lt;script&gt;x&lt;/script&gt; 1 &lt; 2"
