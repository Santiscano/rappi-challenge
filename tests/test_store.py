from datetime import datetime, timedelta

from rappi_challenge.modulo2_3_alertas_agente.models.alert import Alert, RiskLevel
from rappi_challenge.modulo2_3_alertas_agente.repositories.alertStore import AlertStore

T0 = datetime(2024, 3, 28, 17, 0)


def _alert(risk: RiskLevel, now: datetime) -> Alert:
    """Alerta de prueba para Santiago con el nivel de riesgo indicado."""
    return Alert(zone="Santiago", risk=risk, projected_ratio=2.0, base_ratio=1.3, precip_mm=5.0,
                 rain_start=now + timedelta(hours=1), hours_ahead=1, earnings_from=60, earnings_to=90,
                 act_before=now, created_at=now)


def test_dedup_suprime_y_escala(tmp_path):
    """Regla 4: suprime duplicados, reenvía si escala y vuelve a alertar tras el cooldown."""
    store = AlertStore(tmp_path / "t.db")

    def run(risk, hours):
        """Corre la deduplicación a T0+hours y marca como entregado lo que se envía."""
        now = T0 + timedelta(hours=hours)
        [a] = store.apply_dedup([_alert(risk, now)], now, 3, "test")
        if a.status != "SUPPRESSED":
            store.mark_delivered([a.id])
        return a.status

    assert run(RiskLevel.ALTO, 0) == "NEW"
    assert run(RiskLevel.ALTO, 1) == "SUPPRESSED"      # mismo evento, mismo nivel
    assert run(RiskLevel.CRITICO, 1) == "ESCALATION"   # el riesgo subió → se reenvía
    assert run(RiskLevel.ALTO, 5) == "NEW"             # pasó el cooldown


def test_alerta_no_entregada_se_reintenta(tmp_path):
    """Si Telegram falló (no se marcó delivered), la siguiente corrida vuelve a enviar la alerta."""
    store = AlertStore(tmp_path / "t.db")
    [a] = store.apply_dedup([_alert(RiskLevel.ALTO, T0)], T0, 3, "test")      # no se marca entregada
    [b] = store.apply_dedup([_alert(RiskLevel.ALTO, T0)], T0, 3, "test")
    assert a.status == "NEW" and b.status == "NEW"
    assert len(store.list_alerts()) == 2
