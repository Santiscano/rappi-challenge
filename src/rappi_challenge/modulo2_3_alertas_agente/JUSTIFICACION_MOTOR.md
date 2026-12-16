# Módulo 2 — Justificación de umbrales y reglas del motor

**Fuente de cada número:** `uv run python -m rappi_challenge.modulo2_3_alertas_agente.tools.calibration --backtest`, que recalcula todo desde `RAW_DATA`. No hay valores escritos a mano.

**Modelo:** sale del Módulo 1, P2 y P3. Se compara cada zona-hora contra la misma zona-hora en días secos, en horas de 8 a 22.
- Pedidos: `ln(pedidos/base) = 0.083·(llueve) + 0.018·mm`. La demanda sube igual en todas las zonas.
- Repartidores: `ln(repartidores/base) = β_zona·mm + 0.022·ΔMXN` (R² = 0.79). La oferta cae distinto en cada zona y responde al pago.
- De ahí: **ratio proyectado = ratio_base(zona, hora) · e^(0.083 + (0.018 − β_zona)·mm)**

## 1. ¿Qué umbral de mm/h dispara la alerta? ¿Es igual para todas las zonas?
**No es el mismo para todas.** Hay un piso global de **1 mm/h**: por debajo, el efecto es pequeño (Módulo 1, P2). Encima de ese piso, cada zona tiene su umbral, que es el mm/h a partir del cual su ratio en hora pico supera 1.8:

| Zona | β por mm | Umbral (mm/h) | | Zona | β por mm | Umbral (mm/h) |
|---|---|---|---|---|---|---|
| **Santiago** | −0.093 | **1.7** | | San Pedro | −0.030 | 3.7 |
| **Carretera Nacional** | −0.068 | **2.1** | | MTY_Guadalupe | −0.022 | 3.9 |
| **Santa Catarina** | −0.051 | **2.6** | | Mitras Centro | −0.023 | 4.1 |
| Cumbres P. / Apodaca C. / Escobedo / San Nicolás / Huinalá / Independencia | −0.03 a −0.04 | 2.9–3.7 | | La Fe / **Centro** | −0.03 / −0.02 | 4.3 / **4.8** |

La alerta se dispara si se cumplen las tres condiciones: lluvia ≥ 1 mm/h, probabilidad de precipitación ≥ 40% y ratio proyectado ≥ 1.5 (nivel MEDIO). El modelo usa la línea base **de esa hora**, así que la misma lluvia en hora valle normalmente no alerta. Eso evita repetir el gasto ineficiente de P4.

Niveles según ratio proyectado: BAJO < 1.5 ≤ MEDIO < 1.8 ≤ ALTO < 2.2 ≤ CRÍTICO.

**Backtest** (los 30 días, con la lluvia real como si fuera el forecast, solo horas sin campaña de earnings):
- el disparo en nivel MEDIO **captura el 96.6%** de las zona-horas que se saturaron;
- **el 98%** de las alertas terminó con un ratio de 1.5 o más (casi ninguna falsa alarma);
- clasificar como ALTO tiene **precision 96%** y recall 69%;
- error medio del ratio proyectado: **0.30**.

## 2. ¿Con cuánta anticipación actuar? (forecast a 1h vs 3h)
- **La saturación llega en la misma hora que la lluvia** (Δratio +0.51 en la primera hora con lluvia y ~0 en la hora previa). Por eso esperar a que llueva es tarde: los repartidores necesitan tiempo para conectarse.
- Si llueve en la hora t, la lluvia **persiste con 78% de probabilidad en t+1, 56% en t+2 y 34% en t+3**, y los episodios duran ~4–5h.
- **Decisión:** el motor mira **3h** hacia adelante y la acción vence **60 min antes** del inicio de la lluvia.
  - Lluvia en h+1 o h+2: alerta con su nivel completo.
  - Lluvia en h+3: **baja un nivel** y se marca como "preparación".
  - Así se equilibra la ventana para reaccionar contra la precisión del forecast.

## 3. ¿Cuánto subir earnings?
**Y = min(97, X + ln(ratio_proyectado / 1.2) / 0.022)**. X es el earnings típico de esa zona-hora en seco, y 0.022 significa que cada MXN extra trae +2.2% de repartidores. El objetivo es llevar el ratio a **1.2**, el borde superior del rango sano, sin sobre-pagar. El tope es **97 MXN**, el máximo pagado en el histórico, para no extrapolar fuera de los datos.

**Validación (contraste del Módulo 1, P5):**

| Noche (19–21 h, lluvia ~9 mm) | Earnings | Ratio |
|---|---|---|
| 28-mar (pagado) | 56 MXN | **2.81** |
| 28-mar (lo que recomienda el motor) | **94.5 MXN** | — |
| 12-mar (misma lluvia, pagado) | **93.4 MXN** | **1.18** |

Lo que recomienda el motor coincide con lo que funcionó el 12-mar.

## 4. ¿Cómo evitar enviar dos veces la misma alerta?
Cada decisión queda registrada en **SQLite** (`data/alerts.db`). La regla:
- Si la misma zona ya alertó dentro de un **cooldown de 3h**, la nueva alerta se **suprime** (3h cubre un episodio típico de lluvia).
- **Excepción:** si el riesgo **escala** (p. ej. ALTO → CRÍTICO), se reenvía marcada como ESCALAMIENTO.
- Lo suprimido también se guarda, para poder auditar qué se decidió y por qué.

## Decisiones técnicas
- **Open-Meteo:** no requiere API key, entrega mm/h (la misma unidad del dataset), acepta 230 coordenadas en 3 requests y es gratis para este volumen.
- **ZONE_POLYGONS:** se pide una grilla de ~2 km recortada a los polígonos. La coordenada que devuelve el API (la celda del modelo) se reasigna a su zona con point-in-polygon.
- **Calidad de datos:** los WKT de **Santiago y Carretera Nacional venían truncados** en 32,767 caracteres, el límite de celda de Excel. Se repararon con la envolvente convexa de los vértices recuperados, y el test verifica que el centroide oficial quede dentro.
- **Resiliencia:** si el API falla, hay 3 reintentos con backoff, luego se usa la caché si tiene menos de 2h, y si no, **no se alerta a ciegas** (el programa sale con código 2).

**Limitaciones:**
- En el histórico la lluvia es un solo valor para toda la ciudad, así que β mezcla clima con comportamiento de los repartidores.
- Con lluvia ligera fuera de hora pico, el modelo **subestima** el ratio (por ejemplo, Santiago a las 16h con 1.8 mm: proyecta 0.96 y el real fue 2.0). Es conservador en el gasto, pero puede alertar tarde.
- Hay pocos eventos de lluvia fuerte: con más meses de datos se podría pasar a un modelo por zona y hora.

## Pruebas que puedes ejecutar

Copia y pega en una terminal desde la raíz del proyecto. `--no-store` evita registrar las alertas en `data/alerts.db`; sin él, las alertas cuentan como entregadas y después el agente (Módulo 3) las suprime por duplicadas.

**Script funcional (2c) con el forecast real de Open-Meteo, en este momento:**
```powershell
uv run rappi-alerts --no-store
```

**Script funcional (2c) repitiendo la tormenta real del 28-mar a las 19h como forecast:**
```powershell
uv run rappi-alerts --simulate 2024-03-28T19 --no-store
```

**Recalcular la calibración y el backtest (de aquí salen todos los números de este documento):**
```powershell
uv run python -m rappi_challenge.modulo2_3_alertas_agente.tools.calibration --backtest
```

**Módulo 3: flujo completo motor → Gemini → Telegram con la misma tormenta.** Antes de la demo, borra `data/alerts.db` para empezar sin historial de dedup:
```powershell
uv run rappi-agent --simulate 2024-03-28T19 --dry-run   # Gemini, sin enviar a Telegram
uv run rappi-agent --simulate 2024-03-28T19             # Gemini + envío real a Telegram
```

**Módulo 3: API → motor → Gemini → Telegram** Antes de la demo, borra `data/alerts.db` para empezar sin historial de dedup:
```powershell
uv run fastapi dev
```
