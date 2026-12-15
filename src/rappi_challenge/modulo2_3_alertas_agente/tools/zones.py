"""Geografía de zonas: carga los polígonos WKT (hoja ZONE_POLYGONS), repara los truncados,
genera puntos de muestreo para el weather API y asigna coordenadas → zona (point-in-polygon)."""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from shapely import wkt
from shapely.errors import GEOSException
from shapely.geometry import MultiPoint, Point
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

log = logging.getLogger(__name__)

EXCEL_CELL_LIMIT = 32767  # Excel corta el texto de una celda en este largo
_COORD = re.compile(r"(-?\d+\.\d+)\s+(-?\d+\.\d+)")
KM_PER_DEG = 111.32


def parse_wkt(zone: str, text: str) -> Tuple[BaseGeometry, bool]:
    """Devuelve (geometría, fue_reparada).

    En el Excel, Santiago y Carretera Nacional vienen truncados en 32,767 caracteres
    (límite de celda), así que el WKT no cierra y shapely no lo puede leer. Recuperamos los
    vértices completos y usamos su envolvente convexa: cerrar el anillo "a la fuerza" crea
    auto-intersecciones y deja fuera el centroide de la zona.
    """
    try:
        geom = wkt.loads(text)
        if not geom.is_valid:
            geom = geom.buffer(0)
        return geom, False
    except GEOSException:
        coords = [(float(x), float(y)) for x, y in _COORD.findall(text)]
        if len(text) >= EXCEL_CELL_LIMIT:
            coords = coords[:-1]  # el último par puede venir cortado a la mitad
        if len(coords) < 3:
            raise ValueError(f"WKT irrecuperable para la zona {zone}")
        log.warning("WKT de '%s' truncado (%d chars). Reparado con envolvente convexa de %d vértices.",
                    zone, len(text), len(coords))
        return MultiPoint(coords).convex_hull, True


@dataclass
class ZoneMap:
    """Mapa de zonas de la ciudad: polígonos + índice espacial para ubicar coordenadas."""
    geometries: Dict[str, BaseGeometry]
    repaired: List[str]

    def __post_init__(self):
        """Construye el índice espacial (STRtree) para que point-in-polygon sea rápido con muchas zonas."""
        self._names = list(self.geometries)
        self._tree = STRtree([self.geometries[n] for n in self._names])

    # ---------- construcción ----------
    @classmethod
    def from_excel(cls, path: Path, sheet: str = "ZONE_POLYGONS") -> "ZoneMap":
        """Crea el mapa leyendo la hoja ZONE_POLYGONS (reparando WKT truncados)."""
        df = pd.read_excel(path, sheet_name=sheet)
        geoms, repaired = {}, []
        for row in df.itertuples():
            geom, was_repaired = parse_wkt(row.ZONE_NAME, row.GEOMETRY_WKT)
            geoms[row.ZONE_NAME] = geom
            if was_repaired:
                repaired.append(row.ZONE_NAME)
        return cls(geoms, repaired)

    @property
    def zones(self) -> List[str]:
        """Nombres de las zonas."""
        return list(self._names)

    # ---------- point-in-polygon ----------
    def zone_of(self, lat: float, lon: float) -> Optional[str]:
        """Zona que contiene la coordenada (Point recibe longitud, latitud). None si cae fuera."""
        p = Point(lon, lat)
        for idx in self._tree.query(p):
            name = self._names[int(idx)]
            if self.geometries[name].contains(p):
                return name
        return None

    # ---------- muestreo para el weather API ----------
    def sample_points(self, step_deg: float = 0.02) -> List[Tuple[float, float, str]]:
        """Grilla regular (~2 km) recortada a los polígonos + 1 punto representativo por zona,
        para que hasta la zona más pequeña (Independencia, ~5 km²) tenga al menos un punto.
        Devuelve [(lat, lon, zona)]."""
        minx = min(g.bounds[0] for g in self.geometries.values())
        miny = min(g.bounds[1] for g in self.geometries.values())
        maxx = max(g.bounds[2] for g in self.geometries.values())
        maxy = max(g.bounds[3] for g in self.geometries.values())
        points = []
        for lon in np.arange(minx, maxx, step_deg):
            for lat in np.arange(miny, maxy, step_deg):
                zone = self.zone_of(lat, lon)
                if zone:
                    points.append((round(float(lat), 4), round(float(lon), 4), zone))
        for name, geom in self.geometries.items():
            rp = geom.representative_point()
            points.append((round(rp.y, 4), round(rp.x, 4), name))
        return points

    # ---------- vecindad (zonas secundarias) ----------
    def neighbors(self, zone: str, max_km: float) -> List[str]:
        """Zonas cuya frontera está a menos de `max_km` de la zona dada (para 'zonas secundarias')."""
        g = self.geometries[zone]
        out = []
        for name, other in self.geometries.items():
            if name != zone and g.distance(other) * KM_PER_DEG * math.cos(math.radians(g.centroid.y)) <= max_km:
                out.append(name)
        return out
