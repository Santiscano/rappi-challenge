"""Proveedores de clima. Todos cumplen la misma interfaz (WeatherProvider), así el motor no sabe
si los datos vienen de Open-Meteo, de otro API o de una repetición histórica."""
from __future__ import annotations

import json
import logging
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Protocol, Tuple

import pandas as pd
import requests

from ..core.settings import AgentSettings, get_agent_settings
from ..models.zoneHourForecast import ZoneHourForecast
from .zones import ZoneMap

log = logging.getLogger(__name__)


class WeatherUnavailable(RuntimeError):
    """El API no respondió y no hay caché reciente: el sistema no debe alertar a ciegas."""


class WeatherProvider(Protocol):
    """Interfaz común de los proveedores de clima: cualquier clase con `fetch(now)` sirve."""
    def fetch(self, now: datetime) -> List[ZoneHourForecast]:
        """Devuelve la lluvia pronosticada por zona y hora a partir de `now`."""
        ...


def _aggregate(records: List[dict]) -> List[ZoneHourForecast]:
    """Puntos de la grilla → un valor por zona-hora (promedio para el modelo, máximo informativo)."""
    groups: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for r in records:
        groups[(r["zone"], r["time"])].append(r)
    out = []
    for (zone, t), rows in groups.items():
        mm = [r["precip"] for r in rows]
        probs = [r["prob"] for r in rows if r["prob"] is not None]
        out.append(ZoneHourForecast(zone=zone, time=datetime.fromisoformat(t),
                                    precip_mm=sum(mm) / len(mm), precip_max_mm=max(mm),
                                    probability=max(probs) if probs else 100.0))
    return out


class OpenMeteoProvider:
    """Open-Meteo: sin API key, precipitación en mm/h (misma unidad que el dataset) y varias
    coordenadas por request. Cada coordenada DEVUELTA (ajustada a la grilla del modelo) se
    vuelve a asignar a su zona con point-in-polygon."""

    def __init__(self, zone_map: ZoneMap, settings: Optional[AgentSettings] = None):
        """Guarda la config y genera (una vez) los puntos de muestreo dentro de los polígonos."""
        self.settings = settings or get_agent_settings()
        self.zone_map = zone_map
        self.points = zone_map.sample_points(self.settings.grid_step_deg)
        log.info("Open-Meteo: %d puntos de muestreo sobre %d zonas", len(self.points), len(zone_map.zones))

    def fetch(self, now: datetime) -> List[ZoneHourForecast]:
        """Consulta Open-Meteo; si falla, usa la caché reciente. Devuelve el forecast agregado por zona-hora."""
        try:
            records = self._fetch_records()
            self._save_cache(records)
        except (requests.RequestException, ValueError, KeyError) as exc:
            log.error("Open-Meteo no disponible (%s). Intentando caché…", exc)
            records = self._load_cache()
        return _aggregate(records)

    # ---------- HTTP ----------
    def _fetch_records(self) -> List[dict]:
        """Pide el forecast de todos los puntos (en lotes) y asigna cada coordenada devuelta a su zona."""
        locations = []  # (zona pedida, respuesta del API)
        for i in range(0, len(self.points), self.settings.api_batch_size):
            batch = self.points[i:i + self.settings.api_batch_size]
            payload = self._get(batch)
            payload = payload if isinstance(payload, list) else [payload]   # 1 punto → dict
            locations += [(req_zone, loc) for (_, _, req_zone), loc in zip(batch, payload)]

        records, seen, covered = [], set(), set()
        for req_zone, loc in locations:
            lat, lon = loc["latitude"], loc["longitude"]
            # point-in-polygon sobre la coordenada DEVUELTA (celda del modelo); si cae fuera → zona pedida
            zone = self.zone_map.zone_of(lat, lon) or req_zone
            self._add(records, seen, zone, loc)
            covered.add(zone)
        # zonas muy pequeñas (Independencia ~5 km²) pueden quedar sin celda propia: su celda cae en la
        # zona vecina. En ese caso usamos la celda más cercana a sus puntos pedidos.
        for req_zone, loc in locations:
            if req_zone not in covered:
                log.info("Zona '%s' sin celda propia en el modelo: usando la más cercana", req_zone)
                self._add(records, seen, req_zone, loc)
        return records

    @staticmethod
    def _add(records: List[dict], seen: set, zone: str, loc: dict) -> None:
        """Agrega las horas de una ubicación del API a la lista de registros (sin repetir celdas)."""
        lat, lon = loc["latitude"], loc["longitude"]
        if (lat, lon, zone) in seen:   # varios puntos pueden caer en la misma celda del modelo
            return
        seen.add((lat, lon, zone))
        h = loc["hourly"]
        probs = h.get("precipitation_probability") or [None] * len(h["time"])
        for t, mm, pr in zip(h["time"], h["precipitation"], probs):
            records.append({"zone": zone, "time": t, "precip": float(mm or 0.0), "prob": pr, "lat": lat, "lon": lon})

    def _get(self, batch) -> object:
        """Hace un request HTTP a Open-Meteo para un lote de puntos, con timeout y reintentos con backoff."""
        params = {
            "latitude": ",".join(str(p[0]) for p in batch),
            "longitude": ",".join(str(p[1]) for p in batch),
            "hourly": "precipitation,precipitation_probability",
            "forecast_hours": self.settings.horizon_h + 1,
            "timezone": self.settings.timezone,
        }
        for attempt in range(1, self.settings.api_retries + 1):
            try:
                resp = requests.get(self.settings.open_meteo_url, params=params, timeout=self.settings.api_timeout_s)
                resp.raise_for_status()
                return resp.json()
            except requests.RequestException as exc:
                if attempt == self.settings.api_retries:
                    raise
                wait = 2 ** (attempt - 1)
                log.warning("Intento %d/%d falló (%s). Reintentando en %ds", attempt, self.settings.api_retries, exc, wait)
                time.sleep(wait)

    # ---------- caché (resiliencia si el API cae) ----------
    def _save_cache(self, records: List[dict]) -> None:
        """Guarda la última respuesta válida del API en disco (respaldo si el API cae después)."""
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings.weather_cache_path.write_text(json.dumps({"fetched_at": datetime.now().isoformat(),
                                                         "records": records}))

    def _load_cache(self) -> List[dict]:
        """Lee la caché si tiene menos de `cache_max_age_h` horas; si no, lanza WeatherUnavailable."""
        path = self.settings.weather_cache_path
        if not path.exists():
            raise WeatherUnavailable("Sin respuesta del API y sin caché.")
        cache = json.loads(path.read_text())
        age = datetime.now() - datetime.fromisoformat(cache["fetched_at"])
        if age > timedelta(hours=self.settings.cache_max_age_h):
            raise WeatherUnavailable(f"Sin respuesta del API y la caché tiene {age} (máx {self.settings.cache_max_age_h}h).")
        log.warning("Usando caché de hace %s", str(age).split(".")[0])
        return cache["records"]


class HistoricalReplayProvider:
    """Modo --simulate: repite la precipitación REAL de una fecha-hora del dataset como si fuera el
    forecast. Sirve para la demo cuando hoy no llueve en Monterrey."""

    def __init__(self, settings: Optional[AgentSettings] = None):
        """Carga del Excel la precipitación histórica por zona y hora."""
        settings = settings or get_agent_settings()
        df = pd.read_excel(settings.dataset_path, sheet_name="RAW_DATA")
        df["TIME"] = pd.to_datetime(df["DATE"]) + pd.to_timedelta(df["HOUR"], unit="h")
        self.df = df[["ZONE", "TIME", "PRECIPITATION_MM"]]
        self.horizon_h = settings.horizon_h

    def fetch(self, now: datetime) -> List[ZoneHourForecast]:
        """Devuelve la lluvia real del dataset entre `now` y `now + horizonte`, como si fuera un forecast."""
        start = now.replace(minute=0, second=0, microsecond=0)
        window = self.df[(self.df.TIME >= start) & (self.df.TIME <= start + timedelta(hours=self.horizon_h))]
        if window.empty:
            raise WeatherUnavailable(f"No hay datos históricos para {start}")
        return [ZoneHourForecast(zone=r.ZONE, time=r.TIME.to_pydatetime(), precip_mm=float(r.PRECIPITATION_MM),
                                 precip_max_mm=float(r.PRECIPITATION_MM), probability=100.0)
                for r in window.itertuples()]
