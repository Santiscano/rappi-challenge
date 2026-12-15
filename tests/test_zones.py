import pandas as pd

from rappi_challenge.modulo2_3_alertas_agente.tools.zones import ZoneMap, parse_wkt


def test_14_zonas_validas(zone_map: ZoneMap):
    """Las 14 zonas cargan como geometrías válidas."""
    assert len(zone_map.zones) == 14
    assert all(g.is_valid and g.area > 0 for g in zone_map.geometries.values())


def test_reparacion_wkt_truncados(zone_map: ZoneMap, settings):
    """Los 2 WKT truncados se reparan y cada centroide oficial cae en su zona."""
    assert sorted(zone_map.repaired) == ["Carretera Nacional", "Santiago"]
    info = pd.read_excel(settings.dataset_path, sheet_name="ZONE_INFO")
    for r in info.itertuples():  # todo centroide oficial cae dentro de su polígono (incluye los reparados)
        assert zone_map.zone_of(r.LATITUDE_CENTER, r.LONGITUDE_CENTER) == r.ZONE


def test_point_in_polygon_fuera_de_la_ciudad(zone_map: ZoneMap):
    """Una coordenada fuera de Monterrey no se asigna a ninguna zona."""
    assert zone_map.zone_of(19.43, -99.13) is None  # CDMX


def test_parse_wkt_irrecuperable():
    """Un WKT sin vértices suficientes lanza error claro."""
    import pytest
    with pytest.raises(ValueError):
        parse_wkt("X", "POLYGON ((-100.1 25.1")


def test_muestreo_cubre_todas_las_zonas(zone_map: ZoneMap):
    """La grilla de muestreo incluye al menos un punto por zona."""
    zones = {z for _, _, z in zone_map.sample_points(0.02)}
    assert zones == set(zone_map.zones)
