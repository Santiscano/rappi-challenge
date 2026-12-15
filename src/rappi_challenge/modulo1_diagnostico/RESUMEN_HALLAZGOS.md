# Módulo 1 — Resumen de hallazgos (1 página)

**Datos:** 30 días × 24 h × 14 zonas de Monterrey (10,080 filas, sin nulos). `RATIO = ORDERS / CONNECTED_RT`.
**Método:** cada efecto se mide contra *la misma zona a la misma hora en días secos* (línea base) y se valida con regresión con controles de hora, zona y día de semana. Así evitamos confundir "llueve" con "es hora pico".

| # | Pregunta | Hallazgo | Número clave |
|---|---|---|---|
| **P1** | ¿Cuándo y dónde se satura? | La saturación es casi exclusivamente de **horas pico: 12–14 h (almuerzo) y 19–21 h (cena)**. En seco, todas las zonas se saturan parecido (11–22% de las horas pico); San Nicolás y MTY_Guadalupe son las más altas en seco. Fuera de pico hay sobre-oferta (madrugada y 7 h: ratio < 0.5). | **97%** de las 513 zona-horas saturadas del mes ocurren en esas 6 horas. Pico 14 h: 28% de las zona-horas saturadas. |
| **P2** | ¿Qué variable externa deteriora el ratio? | **La lluvia.** Mecanismo "tijera": **suben los pedidos** (la gente no sale) **y bajan los repartidores** (no quieren manejar moto con lluvia). | Con lluvia ≥1 mm/h: pedidos **+22%**, repartidores **−24%** → ratio **1.16 → 1.93**, saturación **6% → 46%**. Regresión: **+0.12 de ratio por cada mm/h** (p<0.001). |
| **P3** | ¿Todas las zonas reaccionan igual? | No. La demanda sube igual en todas (~+22%), pero **la oferta cae muy distinto**. Las más vulnerables son zonas **periféricas, en altura o de solo carretera**: menos repartidores dispuestos a ir con lluvia. | **Santiago** (montaña, ~500 m): repartidores −46%, ratio 2.77, 83% saturado. **Carretera Nacional** (−40%, 2.40). **Santa Catarina** (cerros, −31%, 2.09). **Apodaca-Huinalá** (industrial, −29%, 1.97). Correlación Δratio vs caída de oferta: **−0.98**; vs alza de demanda: −0.02. |
| **P4** | ¿Earnings bien calibrado? | Hubo 7 campañas de ciudad (las 14 zonas > 65 MXN a la vez). **3 fueron bien usadas (con lluvia) y 4 fueron gasto ineficiente (sin lluvia, en horas valle).** Además faltó incentivo en días de lluvia fuerte. | **Ineficientes:** 03-mar (8–11 h), 07-mar (15–17 h), 14-mar (9–12 h), 22-mar (15–18 h): ~86 MXN, ratio **0.42**, 77% de zonas en sobre-oferta, **≈ 36,000 MXN extra sin retorno**. **Eficientes:** 12, 15 y 20-mar (con lluvia, ratio sano 1.06–1.33). **Sin incentivo con lluvia fuerte:** 05, 08 y 28-mar → saturación (28-mar: ratio 2.46). |
| **P5** | ¿Relación earnings ↔ saturación? | **No es simple: es condicional.** La correlación cruda es +0.10 (engañosa: Ops sube earnings cuando ya hay demanda). Controlando, **subir earnings atrae repartidores y baja el ratio**, pero **solo sirve cuando hay presión de demanda** (pico o lluvia). En hora valle solo genera sobre-oferta. | Lluvia: earnings ≤62 → ratio 2.07 / 55% saturado; >75 → **1.12 / 1% saturado**. Pico seco: 1.73 → 1.03. Valle seco con boost: **0.42** (75% sobre-oferta). Prueba natural: **12-mar vs 28-mar**, misma lluvia 19–21 h: 93 MXN → 372 repartidores, ratio 1.18; 56 MXN → 154 repartidores, ratio **2.81**. Efecto por MXN es **1.5×** mayor con lluvia. |

**Impacto e implicación para el Módulo 2**
1. **Disparador:** lluvia ≥ 1 mm/h en hora pico (o cercana) → riesgo alto de saturación (46% vs 6%).
2. **Priorizar** Santiago, Carretera Nacional, Santa Catarina y Apodaca-Huinalá (se saturan con menos lluvia).
3. **Acción:** subir earnings a ~75–90 MXN *solo* en la zona-hora con lluvia; la evidencia muestra que eso lleva el ratio al rango sano.
4. **No** lanzar boosts en horas valle sin lluvia: ahí se pierden ~9,000 MXN por campaña.

**Limitaciones:** la lluvia es un solo valor para toda la ciudad (no varía por zona); 30 días y 13 días con lluvia → pocos eventos fuertes; datos sintéticos; las decisiones de earnings no son aleatorias (por eso usamos comparaciones con la misma hora y el "experimento natural" 12 vs 28-mar en vez de la correlación simple).


### Patrones encontrados e impacto cuantificado en la operación
Base del mes: **95,158 pedidos** en 10,080 zona-horas. Saturación = ratio > 1.8; sobre-oferta = ratio < 0.5.

| # | Patrón encontrado | Impacto cuantificado en la operación |
|---|---|---|
| 1 | **La saturación se concentra en dos picos de demanda**: 12–14 h y 19–21 h. | 513 zona-horas saturadas en el mes (5% del tiempo), pero en ellas entraron **13,657 pedidos (14% de todos los pedidos del mes)**. El 97% de esas zona-horas cae en esas 6 horas. Para llevarlas a un ratio sano (1.2) hacían falta **~5,200 horas-repartidor** adicionales, y quedaron **~5,950 pedidos por encima de la capacidad sana**: son los pedidos en riesgo de demora o pérdida. |
| 2 | **Fuera de los picos sobran repartidores** (madrugada, 7 h y 23–0 h). | El **22% de las zona-horas** está en sobre-oferta, lo que equivale a **~7,600 horas-repartidor ociosas** al mes (costo sin retorno). |
| 3 | **La lluvia es el detonante externo** (efecto tijera: pedidos +22%, repartidores −24%). | Llueve ≥1 mm/h solo en el **4% de las zona-horas**, pero ahí ocurre el **29% de las saturaciones** (151 de 513). Con lluvia, la probabilidad de saturar pasa de **6% a 46%** (×7.7), y cada mm/h suma **+0.12 al ratio**. |
| 4 | **Cuatro zonas se vuelven críticas con la lluvia**: Santiago, Carretera Nacional, Santa Catarina y Apodaca-Huinalá. Allí la oferta de repartidores colapsa. | Son el 29% de las zonas pero concentran el **37% de las saturaciones con lluvia**. En Santiago, el **83% de las horas con lluvia termina saturado** (ratio 2.77) y los repartidores caen −46%. |
| 5 | **Incentivos mal sincronizados**: se suben earnings cuando no hace falta y no se suben cuando sí hace falta. | **4 campañas sin lluvia** (03, 07, 14 y 22-mar) dejaron un ratio de 0.42, con 77% de las zonas en sobre-oferta, y **≈36,000 MXN gastados sin retorno** (~9,000 MXN por campaña). En los **3 días de lluvia fuerte sin incentivo** (05, 08 y 28-mar) la ciudad se saturó; por ejemplo, el 28-mar llegó a un ratio de 2.46. |
| 6 | **El incentivo funciona, pero solo cuando hay presión de demanda.** | Con lluvia, pasar de earnings ≤62 a >75 MXN baja la saturación de **55% a 1%** (ratio 2.07 → 1.12). La comparación 12-mar vs 28-mar, con la misma lluvia y 93 vs 56 MXN, muestra **2.4× más repartidores conectados** (372 vs 154) y un ratio de 1.18 vs 2.81. |

**En una frase:** el problema no es la falta de presupuesto sino el momento en que se usa. Los ~36k MXN de las 4 campañas ineficientes podrían haberse usado en las noches de lluvia sin incentivo (05, 08 y 28-mar), que es justo donde los datos muestran que el incentivo evita la saturación.