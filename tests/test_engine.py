from datetime import datetime, timedelta

from rappi_challenge.modulo2_3_alertas_agente.core.engine import DecisionEngine
from rappi_challenge.modulo2_3_alertas_agente.models.alert import RiskLevel
from rappi_challenge.modulo2_3_alertas_agente.models.zoneHourForecast import ZoneHourForecast

NOW = datetime(2024, 3, 28, 18, 0)


def _forecast(zone_mm: dict, hours_ahead: int = 1, prob: float = 100.0):
    """Crea un forecast falso: {zona: mm} a `hours_ahead` horas de NOW."""
    return [ZoneHourForecast(z, NOW + timedelta(hours=hours_ahead), mm, mm, prob) for z, mm in zone_mm.items()]


def test_umbral_diferenciado_por_zona(calib):
    """Regla 1: el umbral es distinto por zona y nunca baja de 1 mm/h."""
    th = {z: v["threshold_mm"] for z, v in calib["zones"].items()}
    assert th["Santiago"] < th["Centro"]               # la zona más vulnerable satura con menos lluvia
    assert min(th.values()) >= 1.0                       # piso global


def test_sin_lluvia_no_alerta(settings, calib):
    """Sin lluvia no se alerta (evita boosts ineficientes en seco)."""
    eng = DecisionEngine(calib, settings)
    alerts, _ = eng.evaluate(_forecast({z: 0.0 for z in calib["zones"]}), NOW, {})
    assert alerts == []


def test_lluvia_fuerte_en_pico_alerta_con_earnings_concreto(settings, calib):
    """Regla 3: lluvia fuerte en pico genera ALTO+ con un earnings concreto bajo el tope."""
    eng = DecisionEngine(calib, settings)
    alerts, _ = eng.evaluate(_forecast({"Santiago": 8.0}), NOW, {})
    a = alerts[0]
    assert a.zone == "Santiago" and a.risk >= RiskLevel.ALTO
    assert a.earnings_from < a.earnings_to <= settings.earnings_cap_mxn


def test_baja_probabilidad_no_alerta(settings, calib):
    """Control de falsos positivos: con probabilidad baja no se alerta."""
    eng = DecisionEngine(calib, settings)
    alerts, _ = eng.evaluate(_forecast({"Santiago": 8.0}, prob=10), NOW, {})
    assert alerts == []


def test_lluvia_a_3h_baja_un_nivel(settings, calib):
    """Regla 2: si la lluvia está a 3h, la alerta es de preparación y baja un nivel."""
    eng = DecisionEngine(calib, settings)
    near, _ = eng.evaluate(_forecast({"Carretera Nacional": 6.0}, hours_ahead=1), NOW, {})
    far, _ = eng.evaluate(_forecast({"Carretera Nacional": 6.0}, hours_ahead=3), NOW, {})
    if far:
        assert far[0].is_preparation and far[0].risk < near[0].risk


def test_earnings_lleva_ratio_al_objetivo(settings, calib):
    """Si aplicamos el earnings recomendado, el ratio proyectado vuelve a ~1.2 (salvo tope)."""
    import math
    eng = DecisionEngine(calib, settings)
    proj = eng.project_ratio("Centro", 20, 5.0)
    x, y = eng.recommend_earnings("Centro", 20, proj)
    after = proj * math.exp(-calib["model"]["gamma_riders_mxn"] * (y - x))
    assert abs(after - settings.target_ratio) < 0.05 or y == settings.earnings_cap_mxn
