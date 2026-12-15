# %% [markdown]
# # Módulo 1 — Diagnóstico Operacional (Rappi Monterrey)
#
# **Métrica central:** `RATIO = ORDERS / CONNECTED_RT`
# - `< 0.5`  → sobre-oferta (pagamos repartidores sin pedidos)
# - `0.9–1.2` → saludable
# - `> 1.8`  → SATURACIÓN (pérdida de órdenes)
#
# Cada sección responde una pregunta (P1…P5), imprime una tabla corta y guarda un gráfico en `graficos/`.

# %% 0. Carga y preparación de datos
import sys
from pathlib import Path

import matplotlib
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import statsmodels.formula.api as smf

try:  # funciona tanto como script como dentro del notebook
    BASE = Path(__file__).resolve().parent
except NameError:
    BASE = Path.cwd()
DATA = BASE.parents[2] / "data" / "rappi_delivery_case_data.xlsx"
OUT = BASE / "graficos"
OUT.mkdir(exist_ok=True)

pd.set_option("display.width", 200)
sns.set_theme(style="whitegrid")
if "ipykernel" not in sys.modules:
    matplotlib.use("Agg")  # en terminal: solo guarda los PNG, no abre ventanas

SAT, OVER = 1.8, 0.5           # umbrales de negocio
PEAK_HOURS = [12, 13, 14, 19, 20, 21]  # picos de almuerzo y cena (ver P1)
RAIN_MM = 1.0                  # "lluvia relevante": >= 1 mm/hr (ver P2)

df = pd.read_excel(DATA, sheet_name="RAW_DATA")
df["DATE"] = pd.to_datetime(df["DATE"])
df["RATIO"] = df["ORDERS"] / df["CONNECTED_RT"]      # CONNECTED_RT nunca es 0
df["SATURADO"] = df["RATIO"] > SAT
df["SOBREOFERTA"] = df["RATIO"] < OVER
df["LLUVIA"] = df["PRECIPITATION_MM"] >= RAIN_MM
df["PICO"] = df["HOUR"].isin(PEAK_HOURS)
df["DIA_SEMANA"] = df["DATE"].dt.day_name()

print(f"Filas: {len(df):,} | Zonas: {df.ZONE.nunique()} | "
      f"Días: {df.DATE.nunique()} ({df.DATE.min():%Y-%m-%d} a {df.DATE.max():%Y-%m-%d})")
print(f"Nulos: {int(df.isna().sum().sum())} | Horas con lluvia >=1mm: "
      f"{df.loc[df.LLUVIA, ['DATE', 'HOUR']].drop_duplicates().shape[0]} de 720")
# Dato clave de calidad: la precipitación es IGUAL en las 14 zonas a la misma hora
# (es un dato a nivel ciudad), así que las diferencias entre zonas NO vienen de que
# llueva más en una zona, sino de cómo responde cada zona a la misma lluvia.
same_rain = df.groupby(["DATE", "HOUR"])["PRECIPITATION_MM"].nunique().max() == 1
print("¿Precipitación idéntica entre zonas en cada hora?:", same_rain)


# %% [markdown]
# ## P1. ¿En qué horas y zonas se alcanza saturación crítica?

# %% P1
por_hora = df.groupby("HOUR").agg(
    ratio=("RATIO", "mean"), pct_saturado=("SATURADO", "mean"), pct_sobreoferta=("SOBREOFERTA", "mean"))
print((por_hora * [1, 100, 100]).round(1).T.to_string())

# Saturación por zona, separando lluvia vs seco (para no atribuir a la zona lo que es lluvia)
p1_zona = (df[df.PICO].groupby("ZONE")
           .apply(lambda g: pd.Series({
               "% sat. horas pico (seco)": 100 * g.loc[~g.LLUVIA, "SATURADO"].mean(),
               "% sat. horas pico (lluvia)": 100 * g.loc[g.LLUVIA, "SATURADO"].mean(),
               "horas saturadas (total mes)": g["SATURADO"].sum()}))
           .sort_values("% sat. horas pico (lluvia)", ascending=False).round(1))
print("\nSaturación en horas pico por zona:\n", p1_zona.to_string())

total_sat = df.SATURADO.sum()
en_pico = df.loc[df.PICO, "SATURADO"].sum()
print(f"\n=> {total_sat} zona-horas saturadas en el mes; {en_pico} ({en_pico/total_sat:.0%}) "
      f"ocurren en horas pico {PEAK_HOURS}.")

fig, axes = plt.subplots(1, 2, figsize=(16, 6), gridspec_kw={"width_ratios": [1, 1.6]})
ax = axes[0]
ax.plot(por_hora.index, por_hora.ratio, marker="o", color="black")
ax.axhspan(0.9, 1.2, color="green", alpha=.12, label="Saludable 0.9–1.2")
ax.axhline(SAT, color="red", ls="--", label="Saturación 1.8")
ax.axhline(OVER, color="orange", ls="--", label="Sobre-oferta 0.5")
ax.set(title="Ratio promedio por hora (todas las zonas)", xlabel="Hora", ylabel="Órdenes / Repartidor",
       xticks=range(0, 24, 2))
ax.legend()
heat = df.pivot_table(index="ZONE", columns="HOUR", values="SATURADO", aggfunc="mean") * 100
heat = heat.loc[heat.sum(axis=1).sort_values(ascending=False).index]
sns.heatmap(heat, cmap="Reds", ax=axes[1], cbar_kws={"label": "% de días saturado (ratio>1.8)"})
axes[1].set(title="% de días con saturación, por zona y hora", xlabel="Hora", ylabel="")
plt.tight_layout(); plt.savefig(OUT / "P1_saturacion_hora_zona.png", dpi=120); plt.show()


# %% [markdown]
# ## P2. ¿Qué variable externa se correlaciona con el deterioro del ratio? ¿Mecanismo?
# Única variable externa del dataset: **precipitación**. Ojo: llueve sobre todo en la tarde/noche,
# que es cuando ya hay más demanda → comparar "con lluvia vs sin lluvia" a secas está sesgado por la hora.
# Por eso comparamos cada zona-hora con lluvia contra **la misma zona a la misma hora en días secos**.

# %% P2
seco = df[df.PRECIPITATION_MM == 0]
base = (seco.groupby(["ZONE", "HOUR"])[["RATIO", "ORDERS", "CONNECTED_RT"]].mean()
        .add_suffix("_BASE").reset_index())
df = df.merge(base, on=["ZONE", "HOUR"], how="left")
df["DELTA_RATIO"] = df.RATIO - df.RATIO_BASE
df["LIFT_ORD"] = df.ORDERS / df.ORDERS_BASE - 1
df["LIFT_RT"] = df.CONNECTED_RT / df.CONNECTED_RT_BASE - 1

# Para aislar el efecto "puro" de la lluvia excluimos las horas donde Ops subió earnings
# (>75 MXN) — ese incentivo atrae repartidores y escondería el efecto (ver P5).
df["BOOST"] = df.EARNINGS > 75
activo = df[df.HOUR.between(8, 22) & ~df.BOOST]
activo = activo.assign(BIN_LLUVIA=pd.cut(activo.PRECIPITATION_MM, [-.1, 0, 1, 3, 5, 8, 20],
                       labels=["0", "0–1", "1–3", "3–5", "5–8", ">8"]))
p2 = activo.groupby("BIN_LLUVIA", observed=True).agg(
    n=("RATIO", "size"), ratio=("RATIO", "mean"), ratio_base_misma_hora=("RATIO_BASE", "mean"),
    cambio_ordenes=("LIFT_ORD", "mean"), cambio_repartidores=("LIFT_RT", "mean"),
    pct_saturado=("SATURADO", "mean"))
print(p2.round(2).to_string())

# Regresión con controles: hora, zona y día de la semana (efectos fijos)
m_ratio = smf.ols("RATIO ~ PRECIPITATION_MM + C(HOUR) + C(ZONE) + C(DIA_SEMANA)", activo).fit()
m_ord = smf.ols("ORDERS ~ PRECIPITATION_MM + C(HOUR) + C(ZONE) + C(DIA_SEMANA)", activo).fit()
m_rt = smf.ols("CONNECTED_RT ~ PRECIPITATION_MM + C(HOUR) + C(ZONE) + C(DIA_SEMANA)", activo).fit()
b = lambda m: m.params["PRECIPITATION_MM"]
print(f"\nPor cada +1 mm/hr (controlando hora, zona, día): ratio {b(m_ratio):+.3f} "
      f"(p={m_ratio.pvalues['PRECIPITATION_MM']:.1e}), órdenes {b(m_ord):+.2f}, repartidores {b(m_rt):+.2f}")
lluvia = activo[activo.LLUVIA]
print(f"=> Con lluvia >=1mm: órdenes {lluvia.LIFT_ORD.mean():+.0%} y repartidores "
      f"{lluvia.LIFT_RT.mean():+.0%} vs. misma zona-hora en seco. Ratio {lluvia.RATIO_BASE.mean():.2f} → "
      f"{lluvia.RATIO.mean():.2f}; saturación {seco.loc[seco.HOUR.between(8,22),'SATURADO'].mean():.0%} → "
      f"{lluvia.SATURADO.mean():.0%}")

fig, axes = plt.subplots(1, 2, figsize=(15, 5))
x = np.arange(len(p2))
axes[0].bar(x - .2, p2.ratio_base_misma_hora, .4, label="Misma zona-hora en seco", color="lightgray")
axes[0].bar(x + .2, p2.ratio, .4, label="Con esa lluvia", color="steelblue")
axes[0].axhline(SAT, color="red", ls="--", label="Saturación 1.8")
axes[0].set(xticks=x, xticklabels=p2.index, xlabel="Precipitación (mm/hr)", ylabel="Ratio",
            title="Ratio vs lluvia (comparado con su línea base)")
axes[0].legend()
axes[1].bar(x - .2, 100 * p2.cambio_ordenes, .4, label="Órdenes", color="seagreen")
axes[1].bar(x + .2, 100 * p2.cambio_repartidores, .4, label="Repartidores conectados", color="indianred")
axes[1].axhline(0, color="black", lw=.8)
axes[1].set(xticks=x, xticklabels=p2.index, xlabel="Precipitación (mm/hr)", ylabel="% cambio vs seco",
            title="Mecanismo: sube la demanda y baja la oferta (efecto tijera)")
axes[1].legend()
plt.tight_layout(); plt.savefig(OUT / "P2_lluvia_mecanismo.png", dpi=120); plt.show()


# %% [markdown]
# ## P3. ¿Todas las zonas responden igual a la lluvia? ¿Cuáles son más vulnerables y por qué?

# %% P3
info = pd.read_excel(DATA, sheet_name="ZONE_INFO")[["ZONE", "DESCRIPTION"]]
r = activo[activo.LLUVIA]
p3 = (r.groupby("ZONE").agg(ratio_seco=("RATIO_BASE", "mean"), ratio_lluvia=("RATIO", "mean"),
                            delta_ratio=("DELTA_RATIO", "mean"), cambio_ordenes=("LIFT_ORD", "mean"),
                            cambio_repartidores=("LIFT_RT", "mean"), pct_saturado=("SATURADO", "mean"))
      .sort_values("delta_ratio", ascending=False))
# sensibilidad = pendiente del ratio por mm de lluvia en cada zona
p3["ratio_por_mm"] = {z: smf.ols("DELTA_RATIO ~ PRECIPITATION_MM", g).fit().params["PRECIPITATION_MM"]
                      for z, g in activo.groupby("ZONE")}
p3 = p3.merge(info, left_index=True, right_on="ZONE").set_index("ZONE")
print(p3.drop(columns="DESCRIPTION").round(2).to_string())
print("\nTop 4 vulnerables:\n", p3.head(4)["DESCRIPTION"].to_string())
corr = p3[["cambio_ordenes", "cambio_repartidores"]].corrwith(p3.delta_ratio)
print(f"\nCorrelación entre zonas con Δratio: cambio órdenes {corr.iloc[0]:+.2f} | "
      f"cambio repartidores {corr.iloc[1]:+.2f}  → lo que diferencia a las zonas es la OFERTA.")

fig, axes = plt.subplots(1, 2, figsize=(16, 6))
p3s = p3.sort_values("delta_ratio")
colors = ["crimson" if z in p3.head(4).index else "gray" for z in p3s.index]
axes[0].barh(p3s.index, p3s.ratio_seco, color="lightgray", label="Ratio en seco (misma hora)")
axes[0].barh(p3s.index, p3s.delta_ratio, left=p3s.ratio_seco, color=colors, label="Aumento por lluvia")
axes[0].axvline(SAT, color="red", ls="--", label="Saturación 1.8")
axes[0].set(title="Ratio en lluvia (>=1mm) por zona  (rojo = 4 más vulnerables)", xlabel="Ratio")
axes[0].legend(loc="upper center", bbox_to_anchor=(.5, -.1), ncol=3)
axes[1].barh(p3s.index, 100 * p3s.cambio_ordenes, color="seagreen", label="% cambio órdenes")
axes[1].barh(p3s.index, 100 * p3s.cambio_repartidores, color=colors, label="% cambio repartidores")
axes[1].axvline(0, color="black", lw=.8)
axes[1].set(title="La demanda sube parejo (~+22%); la oferta cae distinto según la zona",
            xlabel="% cambio vs misma zona-hora en seco")
axes[1].legend(loc="upper center", bbox_to_anchor=(.5, -.1), ncol=2)
plt.tight_layout(); plt.savefig(OUT / "P3_sensibilidad_zonas.png", dpi=120); plt.show()


# %% [markdown]
# ## P4. ¿Earnings está bien calibrado durante el mes? ¿Hay gasto ineficiente? Días exactos.
# Earnings "normal" ≈ 49–61 MXN fuera de pico; en picos algunas zonas suben a 67–78 (incentivo por zona).
# Además hay **campañas de ciudad**: horas donde las 14 zonas a la vez están por encima de 65 MXN
# (mínimo entre zonas > 65). Hay un corte limpio: o el mínimo es >69 (campaña) o es <58 (no campaña).
# Para cada campaña evaluamos si había lluvia/saturación que la justificara.

# %% P4
ciudad_h = df.groupby(["DATE", "HOUR"]).agg(
    earnings=("EARNINGS", "mean"), earnings_min=("EARNINGS", "min"), ratio=("RATIO", "mean"),
    lluvia_mm=("PRECIPITATION_MM", "max"), repartidores=("CONNECTED_RT", "sum"), ordenes=("ORDERS", "sum"),
    pct_sobreoferta=("SOBREOFERTA", "mean"), pct_saturado=("SATURADO", "mean")).reset_index()
boost = ciudad_h[ciudad_h.earnings_min > 65].copy()  # campaña ciudad: TODAS las zonas subidas

# Gasto extra = (earnings pagado − earnings típico de esa zona-hora sin boost) × órdenes
tipico = df[~df.BOOST & (df.EARNINGS < 70)].groupby(["ZONE", "HOUR"]).EARNINGS.median().rename("E_TIPICO")
df = df.merge(tipico, on=["ZONE", "HOUR"], how="left")
df["GASTO_EXTRA"] = (df.EARNINGS - df.E_TIPICO).clip(lower=0) * df.ORDERS
extra = df.groupby(["DATE", "HOUR"]).GASTO_EXTRA.sum()
boost["gasto_extra_mxn"] = boost.set_index(["DATE", "HOUR"]).index.map(extra)
boost["veredicto"] = np.where(boost.lluvia_mm >= RAIN_MM, "EFICIENTE (lluvia)", "INEFICIENTE (sin lluvia)")

ventanas = (boost.groupby(["DATE", "veredicto"]).agg(
    horas=("HOUR", lambda h: f"{h.min()}:00–{h.max()+1}:00"), earnings=("earnings", "mean"),
    lluvia_max_mm=("lluvia_mm", "max"), ratio=("ratio", "mean"), pct_sobreoferta=("pct_sobreoferta", "mean"),
    gasto_extra_mxn=("gasto_extra_mxn", "sum")).reset_index())
ventanas["DATE"] = ventanas.DATE.dt.strftime("%Y-%m-%d (%a)")
print(ventanas.round(2).to_string(index=False))
inef = ventanas[ventanas.veredicto.str.startswith("INEF")]
print(f"\n=> {len(inef)} días con boost sin lluvia: {', '.join(inef.DATE)}.\n"
      f"   Ratio promedio {inef.ratio.mean():.2f} (sobre-oferta) con {inef.pct_sobreoferta.mean():.0%} de zonas <0.5.\n"
      f"   Gasto extra en esas ventanas ≈ {inef.gasto_extra_mxn.sum():,.0f} MXN sin retorno.")

# Contraejemplo: días de lluvia fuerte SIN boost (sub-incentivo)
dia_lluvia = (ciudad_h[ciudad_h.lluvia_mm >= 5].groupby("DATE")
              .agg(lluvia_max=("lluvia_mm", "max"), earnings=("earnings", "mean"),
                   ratio=("ratio", "mean"), pct_saturado=("pct_saturado", "mean")))
print("\nHoras con lluvia >=5mm, por día (¿se subió earnings?):\n", dia_lluvia.round(2).to_string())

fig, ax = plt.subplots(figsize=(16, 5))
ts = ciudad_h.assign(ts=ciudad_h.DATE + pd.to_timedelta(ciudad_h.HOUR, "h")).set_index("ts")
ax.plot(ts.index, ts.earnings, color="gray", lw=.8, label="Earnings promedio ciudad (MXN)")
for _, w in boost.iterrows():
    t = w.DATE + pd.Timedelta(hours=int(w.HOUR))
    ax.axvspan(t, t + pd.Timedelta(hours=1), alpha=.35,
               color="green" if w.veredicto.startswith("EF") else "red", lw=0)
ax2 = ax.twinx()
ax2.bar(ts.index, ts.lluvia_mm, width=1/24, color="steelblue", alpha=.6, label="Lluvia (mm/hr)")
ax2.set_ylabel("Lluvia mm/hr"); ax2.set_ylim(0, 40)
ax.set(title="Boosts de earnings: verde = con lluvia (eficiente) | rojo = sin lluvia → sobre-oferta (ineficiente)",
       ylabel="Earnings MXN")
ax.set_xlim(ts.index.min(), ts.index.max())
ax.xaxis.set_major_locator(mdates.DayLocator(interval=2))
ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%b"))
ax.legend(loc="upper left"); ax2.legend(loc="upper right")
plt.tight_layout(); plt.savefig(OUT / "P4_calibracion_earnings.png", dpi=120); plt.show()


# %% [markdown]
# ## P5. ¿Qué relación hay entre earnings y saturación? ¿Simple o condicional?

# %% P5
print(f"Correlación simple earnings–ratio (todo el dataset): {df[['EARNINGS','RATIO']].corr().iloc[0,1]:+.2f}  "
      "← engañosa: Ops sube earnings justo cuando hay más demanda (causalidad inversa)")

df["CONDICION"] = np.select(
    [df.LLUVIA, df.PICO, df.HOUR.between(8, 22)],
    ["Lluvia (>=1mm)", "Seco – hora pico", "Seco – fuera de pico"], default="Madrugada")
df["BANDA_EARN"] = pd.cut(df.EARNINGS, [0, 62, 75, 200], labels=["Base ≤62", "Medio 62–75", "Boost >75"])
p5 = (df[df.CONDICION != "Madrugada"].groupby(["CONDICION", "BANDA_EARN"], observed=True)
      .agg(n=("RATIO", "size"), ratio=("RATIO", "mean"), pct_saturado=("SATURADO", "mean"),
           pct_sobreoferta=("SOBREOFERTA", "mean"), repartidores=("CONNECTED_RT", "mean")))
print(p5.round(2).to_string())

m5 = smf.ols("RATIO ~ EARNINGS * LLUVIA + C(HOUR) + C(ZONE)", df).fit()
print(f"\nRegresión (controla hora y zona): efecto de +1 MXN sobre el ratio en seco = "
      f"{m5.params['EARNINGS']:+.3f}; en lluvia = {m5.params['EARNINGS'] + m5.params['EARNINGS:LLUVIA[T.True]']:+.3f} "
      f"(interacción p={m5.pvalues['EARNINGS:LLUVIA[T.True]']:.1e}) → el incentivo rinde ~"
      f"{(m5.params['EARNINGS'] + m5.params['EARNINGS:LLUVIA[T.True]']) / m5.params['EARNINGS']:.1f}x más con lluvia.")

# Experimento natural: misma lluvia fuerte, distinta decisión de earnings
cmp = ciudad_h[ciudad_h.HOUR.isin([19, 20, 21]) & ciudad_h.DATE.isin(pd.to_datetime(["2024-03-12", "2024-03-28"]))]
print("\nMisma lluvia (19–21h, ~8–10mm), distinta decisión:\n",
      cmp.groupby("DATE")[["lluvia_mm", "earnings", "repartidores", "ordenes", "ratio"]].mean().round(2).to_string())

fig, axes = plt.subplots(1, 2, figsize=(15, 5))
p5r = p5.reset_index()
order = ["Seco – fuera de pico", "Seco – hora pico", "Lluvia (>=1mm)"]
sns.barplot(data=p5r, x="CONDICION", y="ratio", hue="BANDA_EARN", order=order, ax=axes[0], palette="Blues")
axes[0].axhline(SAT, color="red", ls="--"); axes[0].axhline(OVER, color="orange", ls="--")
axes[0].axhspan(0.9, 1.2, color="green", alpha=.1)
axes[0].set(title="Ratio según earnings y condición", xlabel="", ylabel="Ratio")
sns.barplot(data=p5r.assign(pct=100 * p5r.pct_saturado), x="CONDICION", y="pct", hue="BANDA_EARN",
            order=order, ax=axes[1], palette="Reds")
axes[1].set(title="% de zona-horas saturadas", xlabel="", ylabel="% saturado")
plt.tight_layout(); plt.savefig(OUT / "P5_earnings_vs_saturacion.png", dpi=120); plt.show()

print("\n✅ Listo. Gráficos guardados en:", OUT)
