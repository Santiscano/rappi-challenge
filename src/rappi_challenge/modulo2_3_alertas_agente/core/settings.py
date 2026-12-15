"""Configuración del agente y del motor de alertas.

Se lee de variables de entorno o del archivo .env en la raíz del proyecto.
Nunca se escriben llaves en el código (ver .env.example).
"""

from functools import lru_cache
from pathlib import Path
from typing import ClassVar, Self

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DATASET_FILENAME = "rappi_delivery_case_data.xlsx"
DOCX_FILENAME = "rappi_ai_engineer_case.docx"


def find_project_root(start: Path | None = None) -> Path:
    """Busca hacia arriba la raíz del proyecto, identificada por el Excel dentro de data/."""
    candidates = [start or Path.cwd(), Path(__file__).resolve()]
    for origin in candidates:
        for folder in [origin, *origin.parents]:
            if (folder / "data" / DATASET_FILENAME).exists():
                return folder
    return Path.cwd()  # fallback: no se encontró, usar cwd (el error saldrá al intentar leer el Excel)


class AgentSettings(BaseSettings):
    """Configuración unificada del agente y del motor de alertas."""

    REQUIRED_ENV_VARS: ClassVar[tuple[str, ...]] = (
        "GEMINI_API_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    )

    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[4] / ".env",
                                      env_file_encoding="utf-8",
                                      extra="ignore",
                                      populate_by_name=True,
                                      frozen=True)

    # --- LLM (Gemini) ---
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.6-flash"
    gemini_thinking_level: str = "low"         # 3.8 Flash acepta low|medium|high (no permite apagarlo)
    gemini_temperature: float = 0.2            # baja: queremos consistencia, no creatividad
    gemini_timeout_s: float = 20.0
    gemini_price_input_per_m: float = 0.75     # USD por 1M tokens (tarifa vigente hasta 31-dic-2026)
    gemini_price_output_per_m: float = 3.75    # USD por 1M tokens (incluye tokens de "thinking")
    # Respaldo si el modelo principal falla (503 alta demanda, 504, timeout). "" = sin respaldo.
    # Flash-Lite: otra capacidad de servicio que el Flash completo (cuando el Flash está saturado,
    # el Lite suele seguir respondiendo) y más barato. Si también falla, el grafo usa la plantilla.
    gemini_fallback_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_timeout_s: float = 30.0
    gemini_fallback_price_input_per_m: float = 0.30   # USD por 1M tokens (sin cambio de tarifa anunciado)
    gemini_fallback_price_output_per_m: float = 2.50
    llm_max_attempts: int = 2                  # intentos del LLM (el 2º recibe el feedback de validación)

    # --- Telegram ---
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- Comportamiento ---
    dry_run: bool = False                      # True = imprime el mensaje en vez de enviarlo
    scheduler_enabled: bool = True
    scheduler_interval_min: int = 15
    max_detailed_zones: int = 3                # zonas con detalle completo en un mensaje consolidado

    # --- Datos / ciudad (para escalar a otra ciudad basta cambiar estos valores) ---
    city: str = "Monterrey"
    timezone: str = "America/Monterrey"
    dataset_path: Path = Field(
        default_factory=lambda: find_project_root() / "data" / DATASET_FILENAME,
        validation_alias=AliasChoices("RAPPI_DATASET", "DATASET_PATH"),
    )
    docx_path: Path = Field(
        default_factory=lambda: find_project_root() / "data" / DOCX_FILENAME,
        validation_alias=AliasChoices("RAPPI_DOCX", "DOCX_PATH"),
    )
    data_dir: Path = Field(
        default_factory=lambda: find_project_root() / "data",
        validation_alias=AliasChoices("RAPPI_DATA_DIR", "DATA_DIR"),
    )

    # --- Weather API ---
    open_meteo_url: str = "https://api.open-meteo.com/v1/forecast"
    api_timeout_s: float = 10.0
    api_retries: int = 3
    api_batch_size: int = 100
    cache_max_age_h: float = 2.0
    grid_step_deg: float = 0.02

    # --- Reglas de negocio del motor de alertas ---
    horizon_h: int = Field(
        default=3,
        validation_alias=AliasChoices("ALERT_HORIZON_H", "HORIZON_H"),
    )
    min_rain_mm: float = 1.0
    min_precip_probability: float = Field(
        default=40.0,
        validation_alias=AliasChoices("ALERT_MIN_PROB", "MIN_PRECIP_PROBABILITY"),
    )
    saturation_ratio: float = 1.8
    target_ratio: float = Field(
        default=1.2,
        validation_alias=AliasChoices("ALERT_TARGET_RATIO", "TARGET_RATIO"),
    )
    earnings_cap_mxn: float = 97.0
    action_lead_min: int = 60
    cooldown_h: float = Field(
        default=3.0,
        validation_alias=AliasChoices("ALERT_COOLDOWN_H", "COOLDOWN_H"),
    )
    neighbor_km: float = 5.0
    max_secondary_zones: int = 3
    risk_levels: tuple[tuple[float, str], ...] = (
        (2.2, "CRITICO"),
        (1.8, "ALTO"),
        (1.5, "MEDIO"),
        (0.0, "BAJO"),
    )

    @model_validator(mode="after")
    def validate_required_env_vars(self) -> Self:
        missing = [
            env_var for env_var in self.REQUIRED_ENV_VARS
            if not getattr(self, env_var.lower()).strip()
        ]
        if missing:
            raise ValueError(f"Faltan variables de entorno obligatorias: {', '.join(missing)}")
        return self

    @property
    def llm_enabled(self) -> bool:
        """True si hay API key de Gemini (si no, se usa la plantilla sin LLM)."""
        return bool(self.gemini_api_key)

    @property
    def telegram_enabled(self) -> bool:
        """True si el bot de Telegram está configurado (token + chat_id)."""
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    def public_view(self) -> dict:
        """Configuración SIN secretos, para mostrar en /health."""
        return {"llm": self.gemini_model if self.llm_enabled else "plantilla (sin GEMINI_API_KEY)",
                "llm_fallback": (self.gemini_fallback_model or None) if self.llm_enabled else None,
                "telegram": "configurado" if self.telegram_enabled else "no configurado",
                "dry_run": self.dry_run, "scheduler_enabled": self.scheduler_enabled,
                "scheduler_interval_min": self.scheduler_interval_min}

    @property
    def calibration_path(self) -> Path:
        """Ruta del JSON con los parámetros calibrados desde el histórico."""
        return self.data_dir / "calibration.json"

    @property
    def db_path(self) -> Path:
        """Ruta de la base SQLite con el historial de alertas."""
        return self.data_dir / "alerts.db"

    @property
    def weather_cache_path(self) -> Path:
        """Ruta de la última respuesta válida del weather API."""
        return self.data_dir / "weather_cache.json"


@lru_cache
def get_agent_settings() -> AgentSettings:
    """Instancia única de la configuración (se lee el .env una sola vez)."""
    return AgentSettings()