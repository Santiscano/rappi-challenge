"""Calibración del motor con el histórico (RAW_DATA). Aquí nacen TODOS los números del motor.

Modelo (log-lineal, misma lógica de "línea base en seco" del Módulo 1):
    ln(pedidos / base)      = a·LLUEVE + b·mm                 → la demanda sube igual en todas las zonas
    ln(repartidores / base) = β_zona·mm + γ·(earnings − típico) → la oferta cae distinto por zona y responde al pago
    ⇒ ratio_proyectado = ratio_base(zona, hora) · exp(a + (b − β_zona)·mm − γ·Δearnings)

Uso:  uv run python -m rappi_challenge.modulo2_3_alertas_agente.tools.calibration [--backtest]
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from typing import Dict, Optional

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from ..core.settings import AgentSettings, get_agent_settings
from ..models.zoneCalibration import ZoneCalibration

log = logging.getLogger(__name__)
PEAK_HOURS = [12, 13, 14, 19, 20, 21]
CAMPAIGN_MIN_EARNINGS = 65.0  # campaña de ciudad: las 14 zonas por encima de 65 MXN (Módulo 1, P4)


def _load_raw(settings: Optional[AgentSettings] = None) -> pd.DataFrame:
    """Lee RAW_DATA, calcula el ratio y marca las horas con campaña de earnings en toda la ciudad."""
    settings = settings or get_agent_settings()
    df = pd.read_excel(settings.dataset_path, sheet_name="RAW_DATA")
    df["DATE"] = pd.to_datetime(df["DATE"])
    df["RATIO"] = df.ORDERS / df.CONNECTED_RT
    city_min = df.groupby(["DATE", "HOUR"]).EARNINGS.transform("min")
    df["CAMPAIGN"] = city_min > CAMPAIGN_MIN_EARNINGS
    return df


def fit(settings: Optional[AgentSettings] = None) -> dict:
    """Ajusta el modelo con el histórico y guarda data/calibration.json. Devuelve el dict de calibración
    (coeficientes del modelo + línea base, beta y umbral en mm/h de cada zona)."""
    settings = settings or get_agent_settings()
    df = _load_raw(settings)
    dry = df[(df.PRECIPITATION_MM == 0) & ~df.CAMPAIGN]
    base = (dry.groupby(["ZONE", "HOUR"])
            .agg(RB=("RATIO", "mean"), OB=("ORDERS", "mean"), TB=("CONNECTED_RT", "mean"),
                 EB=("EARNINGS", "median"))
            .reset_index())
    d = df.merge(base, on=["ZONE", "HOUR"])
    d["LN_O"] = np.log((d.ORDERS + 0.5) / (d.OB + 0.5))
    d["LN_T"] = np.log(d.CONNECTED_RT / d.TB)
    d["D_EARN"] = d.EARNINGS - d.EB
    d["LLUEVE"] = (d.PRECIPITATION_MM > 0).astype(int)
    active = d[d.HOUR.between(8, 22)]  # horas con operación real (madrugada ~1 pedido/hora es ruido)

    m_orders = smf.ols("LN_O ~ LLUEVE + PRECIPITATION_MM", active).fit()
    m_riders = smf.ols("LN_T ~ PRECIPITATION_MM:C(ZONE) + D_EARN", active).fit()
    a, b = m_orders.params["LLUEVE"], m_orders.params["PRECIPITATION_MM"]
    gamma = m_riders.params["D_EARN"]

    zones = {}
    for zone, g in base.groupby("ZONE"):
        beta = m_riders.params[f"PRECIPITATION_MM:C(ZONE)[{zone}]"]
        rb_peak = g[g.HOUR.isin(PEAK_HOURS)].RB.mean()
        # mm a partir del cual el ratio de hora pico cruza 1.8
        thr = (math.log(settings.saturation_ratio / rb_peak) - a) / (b - beta)
        zones[zone] = {
            "rain_beta": round(beta, 4),
            "threshold_mm": round(max(settings.min_rain_mm, thr), 2),
            "base_ratio": {int(h): round(v, 3) for h, v in zip(g.HOUR, g.RB)},
            "base_earnings": {int(h): round(v, 1) for h, v in zip(g.HOUR, g.EB)},
        }
    calib = {
        "model": {"a_orders_rain": round(a, 4), "b_orders_mm": round(b, 4), "gamma_riders_mxn": round(gamma, 4),
                  "r2_orders": round(m_orders.rsquared, 3), "r2_riders": round(m_riders.rsquared, 3),
                  "n_rows": int(len(active)), "earnings_max_hist": float(df.EARNINGS.max())},
        "zones": zones,
    }
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.calibration_path.write_text(json.dumps(calib, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("Calibración guardada en %s", settings.calibration_path)
    return calib


def load(settings: Optional[AgentSettings] = None) -> dict:
    """Lee calibration.json; si no existe lo genera (primera ejecución)."""
    settings = settings or get_agent_settings()
    if not settings.calibration_path.exists():
        log.info("No hay calibración previa: calibrando desde %s", settings.dataset_path.name)
        return fit(settings)
    return json.loads(settings.calibration_path.read_text(encoding="utf-8"))


def zone_calibrations(calib: dict) -> Dict[str, ZoneCalibration]:
    """Convierte la sección 'zones' del JSON en objetos ZoneCalibration (uno por zona)."""
    return {z: ZoneCalibration(zone=z, rain_beta=v["rain_beta"], threshold_mm=v["threshold_mm"],
                               base_ratio={int(h): r for h, r in v["base_ratio"].items()},
                               base_earnings={int(h): e for h, e in v["base_earnings"].items()})
            for z, v in calib["zones"].items()}


def backtest(calib: dict, settings: Optional[AgentSettings] = None) -> dict:
    """Reproduce los 30 días usando la lluvia REAL como si fuera el forecast perfecto."""
    from ..core.engine import DecisionEngine  # import local para evitar ciclo

    settings = settings or get_agent_settings()
    df = _load_raw(settings)
    engine = DecisionEngine(calib, settings)
    m = calib["model"]
    rows = df[df.HOUR.between(8, 22)].copy()
    cal = zone_calibrations(calib)
    rows["PROJ_TYPICAL"] = [engine.project_ratio(z, h, mm) for z, h, mm in zip(rows.ZONE, rows.HOUR, rows.PRECIPITATION_MM)]
    # para medir el error del modelo incluimos el earnings real pagado
    d_earn = rows.EARNINGS - [cal[z].base_earnings[h] for z, h in zip(rows.ZONE, rows.HOUR)]
    rows["PROJ_ACTUAL_EARN"] = rows.PROJ_TYPICAL * np.exp(-m["gamma_riders_mxn"] * d_earn)

    rain = rows[rows.PRECIPITATION_MM >= settings.min_rain_mm]
    mae = (rain.PROJ_ACTUAL_EARN - rain.RATIO).abs().mean()
    # clasificación: solo horas de lluvia SIN campaña de earnings (si se pagó boost, la saturación se evitó)
    ev = rain[~rain.CAMPAIGN]
    pred = ev.PROJ_TYPICAL >= settings.saturation_ratio
    real = ev.RATIO > settings.saturation_ratio
    tp, fp, fn = int((pred & real).sum()), int((pred & ~real).sum()), int((~pred & real).sum())
    res = {"rain_zone_hours": int(len(rain)), "mae_ratio": round(float(mae), 3),
           "eval_rows_no_campaign": int(len(ev)), "precision": round(tp / max(tp + fp, 1), 3),
           "recall": round(tp / max(tp + fn, 1), 3), "tp": tp, "fp": fp, "fn": fn}
    # recall del DISPARO de alerta (el motor alerta desde MEDIO = ratio proyectado >= 1.5)
    alert = ev.PROJ_TYPICAL >= 1.5
    res["alert_trigger"] = {"recall_saturacion": round(float((alert & real).sum() / max(real.sum(), 1)), 3),
                            "pct_alertas_que_saturaron_o_casi": round(float((ev.RATIO[alert] >= 1.5).mean()), 3)}

    # caso 28-mar 19–21h (lluvia ~9 mm, sin incentivo) vs 12-mar (misma lluvia, 93 MXN)
    case = rows[(rows.DATE == "2024-03-28") & rows.HOUR.isin([19, 20, 21])]
    recs = [engine.recommend_earnings(z, h, p) for z, h, p in zip(case.ZONE, case.HOUR, case.PROJ_TYPICAL)]
    res["case_28mar"] = {"ratio_real": round(float(case.RATIO.mean()), 2),
                         "ratio_proyectado": round(float(case.PROJ_TYPICAL.mean()), 2),
                         "earnings_pagado": round(float(case.EARNINGS.mean()), 1),
                         "earnings_recomendado": round(float(np.mean([r[1] for r in recs])), 1)}
    c12 = rows[(rows.DATE == "2024-03-12") & rows.HOUR.isin([19, 20, 21])]
    res["case_12mar"] = {"ratio_real": round(float(c12.RATIO.mean()), 2),
                         "earnings_pagado": round(float(c12.EARNINGS.mean()), 1)}
    return res


def main():
    """CLI: recalibra, imprime umbrales por zona y, con --backtest, la validación histórica."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(description="Calibra el motor con el histórico")
    p.add_argument("--backtest", action="store_true", help="evalúa el motor sobre los 30 días históricos")
    args = p.parse_args()
    settings = get_agent_settings()
    calib = fit(settings)
    m = calib["model"]
    print(f"\nModelo: pedidos +{m['a_orders_rain']:.3f} (si llueve) +{m['b_orders_mm']:.3f}/mm | "
          f"repartidores +{m['gamma_riders_mxn']:.3f} por MXN extra | R² repartidores={m['r2_riders']}")
    print(f"\n{'Zona':22s} {'β lluvia/mm':>12s} {'umbral mm/h':>12s}")
    for z, v in sorted(calib["zones"].items(), key=lambda kv: kv[1]["threshold_mm"]):
        print(f"{z:22s} {v['rain_beta']:>12.3f} {v['threshold_mm']:>12.2f}")
    if args.backtest:
        print("\nBacktest:", json.dumps(backtest(calib, settings), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
