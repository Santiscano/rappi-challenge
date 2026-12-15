"""Fixtures compartidas de los tests del motor (Módulo 2) y del agente (Módulo 3).
Ningún test lee el .env, escribe en data/ ni llama a Open-Meteo, Gemini o Telegram."""
import pytest

from fakes import STORM, make_settings
from rappi_challenge.modulo2_3_alertas_agente.services.alertPipeline import AlertPipeline
from rappi_challenge.modulo2_3_alertas_agente.tools import calibration
from rappi_challenge.modulo2_3_alertas_agente.tools.consolidate import plan_message
from rappi_challenge.modulo2_3_alertas_agente.tools.zones import ZoneMap


@pytest.fixture(scope="session")
def settings(tmp_path_factory):
    """Configuración de prueba con carpeta de datos temporal."""
    return make_settings(tmp_path_factory.mktemp("data"))


@pytest.fixture(scope="session")
def calib(settings):
    """Calibración calculada desde el Excel (una vez por sesión de tests)."""
    return calibration.fit(settings)


@pytest.fixture(scope="session")
def zone_map(settings):
    """Mapa de zonas cargado desde el Excel."""
    return ZoneMap.from_excel(settings.dataset_path)


@pytest.fixture(scope="session")
def pipeline(tmp_path_factory):
    """Motor real con base de datos temporal (los tests no tocan data/alerts.db)."""
    return AlertPipeline(make_settings(tmp_path_factory.mktemp("agent_data")))


@pytest.fixture
def agent_settings(tmp_path):
    """Configuración del agente sin llaves reales y sin scheduler."""
    return make_settings(tmp_path)


@pytest.fixture(scope="session")
def storm_plan(pipeline):
    """Plan de mensaje para la tormenta del 28-mar (sin registrar en SQLite)."""
    result = pipeline.run(simulate_at=STORM, store=False)
    return plan_message(result.alerts, result.now, 3)
