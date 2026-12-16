# Módulo 3 — Mensaje del agente y preguntas de arquitectura


**Flujo:** Open-Meteo → `DecisionEngine` (Módulo 2) → dedup en SQLite → grafo LangGraph (planificar → redactar con Gemini → validar → enviar) → Telegram.
**Principio de diseño:** *el LLM redacta, no decide.* Riesgo, earnings, horas y zonas los calcula el motor con reglas calibradas desde el histórico. El LLM los convierte en un mensaje que se lee en 10 segundos.

## Flujo del agente: grafo LangGraph

Son dos grafos (`tools/graph.py`). El **grafo principal** (`agente_alertas`) corre el motor y entrega el mensaje. El **subgrafo de redacción** (`redaccion`) es un nodo del principal y se encarga de producir un texto seguro de enviar. Las líneas punteadas son decisiones condicionales.

```mermaid
flowchart TD
    START([inicio]) --> M[correr_motor]
    M -.->|sin alertas nuevas<br/>o sin datos de clima| FIN([fin])
    M -.->|hay alertas| C[elegir_canal]
    C -.->|falta token o chat_id| FIN
    C -.->|canal listo| P[planificar]
    P --> R_IN

    subgraph REDACCION [subgrafo: redaccion]
        R_IN[inicio] -.->|hay GEMINI_API_KEY| LLM[redactar_llm<br/>Gemini 3.6 Flash<br/>respaldo: 3.5 Flash-Lite]
        R_IN -.->|sin API key| TPL[redactar_plantilla]
        LLM -.->|error de API<br/>503, timeout, etc.| TPL
        LLM -.->|borrador| V[validar]
        V -.->|rechazado y quedan intentos:<br/>feedback con los errores| LLM
        V -.->|rechazado sin intentos| TPL
        V -.->|aprobado| R_OUT[fin redacción]
        TPL --> R_OUT
    end

    R_OUT --> E[enviar]
    E --> REG[registrar]
    REG --> FIN
```

> El diagrama que genera LangGraph a partir del código compilado se obtiene con `uv run rappi-agent --graph` (o `GET /api/agent/graph`). Se puede pegar en https://mermaid.live.

### Grafo principal (`agente_alertas`)

| Nodo | Qué hace | Si sale mal |
|---|---|---|
| `correr_motor` | Módulo 2 completo: pronóstico (Open-Meteo o `--simulate`) → riesgo por zona → reglas de disparo → earnings → dedup en SQLite. Registra **todas** las decisiones, también las suprimidas | Sin alertas nuevas → `no_alerts`. API de clima caída y sin caché → `weather_unavailable`. En los dos casos termina **sin llamar al LLM** (costo 0) |
| `elegir_canal` | Elige Telegram en envío real o consola en `dry_run` | Falta token o `chat_id` → `config_error` y termina |
| `planificar` | Consolida todas las alertas en **un mensaje**: ordena por gravedad, deja las 3 peores en detalle y el resto en una línea (`consolidate.py`) | — |
| `redaccion` | Subgrafo (ver abajo): devuelve el texto final y quién lo escribió (modelo o plantilla), con tokens y costo | Nunca falla: el último recurso es la plantilla |
| `enviar` | Envía el texto por el canal elegido (Telegram Bot API, HTML) | Reintenta con backoff ante errores de red o 5xx, respeta `retry_after` en un 429 y, si Telegram no puede leer el HTML, reenvía en texto plano. Si aun así falla, el error queda en `delivery` y sigue a `registrar` |
| `registrar` | Marca las alertas como **entregadas solo si llegaron**; si no, se reintentan en la siguiente corrida. Audita en `notifications` el texto, el canal, el modelo, el motivo de fallback, los tokens y el costo | Estado final `sent` o `failed` |

### Subgrafo de redacción (`redaccion`)

| Nodo | Qué hace |
|---|---|
| `inicio` | Arma la conversación: el JSON del motor (zonas, riesgo, X → Y MXN, horas, histórico, vecinas) como mensaje de usuario. Las reglas de formato van en el system prompt (`prompts.py`) |
| `redactar_llm` | Un intento con Gemini vía LangChain (`ChatPromptTemplate │ ChatGoogleGenerativeAI`). Si el modelo principal responde 503, 504 o timeout, `with_fallbacks` repite la **misma** conversación con Flash-Lite. Suma tokens y costo con la tarifa del modelo que respondió |
| `validar` | Compara el borrador contra el plan del motor: que estén todas las zonas, cada `X → Y MXN` exacto, ningún monto en MXN inventado y el largo dentro del límite de Telegram. Si falla, le devuelve al LLM la lista concreta de errores |
| `redactar_plantilla` | Respaldo determinístico, con el mismo formato y costo 0. Guarda el motivo (`fallback_reason`) y conserva el costo de los intentos fallidos para la auditoría |

**Por qué es un grafo y no una función lineal:** hay cuatro salidas distintas (sin alertas, error de configuración, enviado, fallido) y un **ciclo** de autocorrección (`validar → redactar_llm` con feedback, máximo `LLM_MAX_ATTEMPTS = 2`). Con LangGraph cada rama es explícita, se puede testear por separado con LLM y canal falsos (`tests/`) y se puede dibujar a partir del código.

## 1. ¿El mensaje cumple lo que pide el enunciado?

Mensaje real generado (`--simulate 2024-03-08T14`, redactado por `gemini-3.6-flash`):
```
🔴 CRÍTICO · MTY_Guadalupe ⬆️ ESCALA
🌧 8.4 mm/h desde las 14:00 (ya está lloviendo)
👉 Sube earnings 68 → 97 MXN YA
📊 Lluvia similar en MTY_Guadalupe: ratio 2.57 sin incentivo vs 1.19 con ~88 MXN
👀 Vigila: Carretera Nacional, San Nicolás, Apodaca Centro
```

| Lo que pide el enunciado | Estado | Cómo se resuelve |
|---|---|---|
| Zona afectada y nivel de riesgo | ✅ | `🔴 CRÍTICO · Zona`. Solo se alerta desde MEDIO; BAJO nunca se envía |
| Qué se espera que pase, según eventos históricos similares | ✅ parcial | `📊`: misma zona, misma hora y lluvia ±2 mm en el dataset, comparando sin y con incentivo (`tools/history.py`). El ratio proyectado de hoy no se muestra en el texto |
| Acción concreta con número | ✅ | `Sube earnings X → Y MXN`. La validación **rechaza** el mensaje si falta el X → Y de alguna zona o si aparece un monto que no calculó el motor (`composer.py::validate_message`) |
| Ventana de tiempo para actuar | ✅ | `YA` o `antes de las HH:MM`: 60 min antes de que empiece la lluvia (`consolidate.py::action_deadline`) |
| Zonas secundarias | ✅ | `👀 Vigila`: zonas vecinas por polígono que también están en riesgo, máximo 3 (`engine.py`) |
| Leíble en 10 segundos | ✅ | 5 líneas fijas por zona, en imperativo, sin relleno. Las 3 zonas más graves van en detalle y el resto en una línea cada una |

**Garantías del texto:**
- validación automática del mensaje;
- si la validación falla, un segundo intento con feedback al LLM;
- si vuelve a fallar, una plantilla determinística con el mismo formato.

**Nunca se envía una cifra que no haya calculado el motor.**

**Mejoras posibles (solo de prompt y plantilla, sin tocar el motor):**
- mostrar el ratio esperado de hoy ("ratio esperado 4.2: saturación");
- agregar las zonas vecinas también a las zonas resumidas en una línea.

## 2. Decisiones técnicas: elección del LLM y costo

| Decisión | Por qué |
|---|---|
| **Gemini 3.6 Flash** como redactor | Baja latencia, español nativo y costo bajo. La tarea es redactar con estructura fija, no razonar, así que `temperature=0.2` y `thinking_level=low` |
| **Respaldo `gemini-3.5-flash-lite`** (`with_fallbacks` de LangChain) | Durante las pruebas, los modelos Flash dieron 503/504 por alta demanda y Flash-Lite respondió en 0.5 s. Si el principal falla, la misma conversación pasa al respaldo |
| **Plantilla determinística** como último nivel | El mensaje **siempre** sale, aunque Google esté caído. Queda registrado el motivo (`fallback_reason`) |
| **LangGraph** para orquestar | El flujo tiene ramas reales (sin alertas, error de config, validación rechazada → reintento con feedback, LLM caído → plantilla). Como grafo es explícito, se puede testear y se puede dibujar (`rappi-agent --graph`) |

**Costo medido por mensaje** (de `GET /api/notifications`, con tokens reales):

| Modelo | Tarifa (USD por 1M tokens: entrada / salida) | Costo por mensaje |
|---|---|---|
| gemini-3.6-flash (principal) | 0.75 / 3.75 (sube a 1.50 / 7.50 el 1-ene-2027) | **≈ 0.0016 USD** |
| gemini-3.5-flash-lite (respaldo) | 0.30 / 2.50 | **≈ 0.0005 USD** |
| Plantilla | — | 0 |

Solo se llama al LLM cuando hay alertas nuevas o escaladas. El scheduler corre cada 15 min, pero cuando no llueve no hay costo. Peor caso teórico: 96 corridas por día, todas con alerta, ≈ **0.15 USD/día**.

## 3. ¿Cómo maneja el sistema los falsos positivos? (lluvia pronosticada que no llega)

**Idea central:** los errores no cuestan lo mismo.
- **Falso positivo:** ~30 MXN extra por pedido, durante una hora, en una zona. Está acotado por el tope de 97 MXN.
- **Falso negativo:** saturación. El 28-mar, con lluvia y sin incentivo, el ratio llegó a 2.8. El 12-mar, con la misma lluvia y 93 MXN, quedó en 1.18.

Por eso el sistema prefiere alertar, pero filtra el ruido del pronóstico en varias capas:

| Mecanismo | Estado | Dónde |
|---|---|---|
| Probabilidad de precipitación ≥ 40% (dato de Open-Meteo) | ✅ | `engine.py:77`, `ALERT_MIN_PROB` |
| Lluvia ≥ 1 mm/h: por debajo, el efecto en el ratio es pequeño (Módulo 1, P2) | ✅ | `min_rain_mm` |
| Se usa el **promedio** de mm de las celdas de la zona, no el máximo (conservador) | ✅ | `weather.py` |
| Lluvia recién a 3 h → **baja un nivel** y se marca "preparación" (en h+3 la lluvia persiste solo un 34% de las veces) | ✅ | `engine.py:91-95` |
| La regla depende de la hora: la misma lluvia en hora valle normalmente no alerta | ✅ | `base_ratio[zona][hora]` |
| Tope de 97 MXN: el costo de equivocarse tiene un límite | ✅ | `earnings_cap_mxn` |
| Se reevalúa cada 15 min con el pronóstico actualizado | ✅ | `ports/scheluder.py` |
| Aviso de "falsa alarma: vuelve al earnings normal" cuando la lluvia no llega | ❌ | Trabajo futuro: un mensaje de desescalamiento |
| Medir el error del pronóstico (pronosticado vs ocurrido) | ❌ | El backtest usa la lluvia real como pronóstico perfecto, así que mide el **motor** (precisión del 96% en ALTO), **no** el error de Open-Meteo |

**Respuesta corta:** *"Filtro por probabilidad e intensidad, bajo un nivel la confianza cuando la lluvia está a 3 h, reevalúo cada 15 min y el costo de equivocarme está acotado por el tope. Lo que me falta es el aviso de desescalamiento y medir el error del pronóstico contra lo que realmente pasó."*

## 4. ¿Cómo evitas el alert fatigue?

| Mecanismo | Estado | Dónde |
|---|---|---|
| **Cooldown de 3 h por zona**: cubre un episodio típico de lluvia (4–5 h, con 78% de persistencia a 1 h) | ✅ | `repositories/alertStore.py::apply_dedup`, `ALERT_COOLDOWN_H` |
| **Excepción por escalamiento**: si el riesgo sube (ALTO → CRÍTICO), se reenvía marcada como ⬆️ ESCALA | ✅ | Ídem |
| **Una corrida = un mensaje**, aunque alerten 14 zonas | ✅ | `tools/consolidate.py` |
| Las 3 zonas más graves en detalle y el resto en una línea | ✅ | `max_detailed_zones` |
| Solo desde MEDIO: BAJO nunca se notifica | ✅ | `engine.py:78` |
| Una alerta cuenta como entregada solo si Telegram respondió bien; si no, se reintenta en la siguiente corrida | ✅ | `graph.py::registrar` |
| Auditoría de lo suprimido: qué se decidió no enviar y por qué | ✅ | Tabla `alerts` en SQLite, `GET /api/alerts` |
| Horario silencioso, confirmación ("ack") del Ops Manager, resumen diario | ❌ | Trabajo futuro |

**Demo en vivo:** enviar una hora y repetirla sale `SUPPRESSED`, sin un segundo mensaje.

## 5. ¿Cómo escalarías el sistema a otras ciudades?

**Lo que ya está preparado en código:**

| Pieza | Cómo escala |
|---|---|
| Configuración | Ciudad, zona horaria, dataset y reglas por variables de entorno (`core/settings.py`) |
| **Calibración automática** | Con el histórico de otra ciudad, `calibration.fit()` recalcula β por zona, γ, las líneas base y los umbrales. No hay números escritos a mano en el motor |
| Zonas | Salen de los polígonos WKT: grilla de ~2 km recortada a cada polígono más point-in-polygon. No hay coordenadas escritas a mano |
| Clima | Open-Meteo en lotes: 230 puntos en 3 requests (`api_batch_size`) |
| Arquitectura | Capas separadas (`core`, `services`, `repositories`, `ports`) con dependencias inyectables. El motor no sabe de Telegram ni de la API |

**Lo que hoy no escala** (dicho con honestidad):

| Límite actual | Cómo lo resolvería |
|---|---|
| Una ciudad por proceso (la configuración es un singleton) | Una config por ciudad (YAML) y workers por ciudad detrás de una cola |
| Un solo `calibration.json` | Un job nocturno de calibración por ciudad, versionado |
| SQLite local | Postgres compartido, con la ciudad en la clave de dedup |
| Un solo `chat_id` de Telegram | Ruteo por ciudad o zona hacia el Ops Manager responsable |
| Tope de 97 MXN en la configuración | Derivarlo del máximo histórico de cada ciudad, que ya se calcula como `earnings_max_hist` |
| Open-Meteo gratis es para uso no comercial y tiene límite diario | Plan comercial o un proveedor pago, con caché por celda compartida entre zonas |
| Ciudades sin histórico (*cold start*) | Usar los coeficientes compartidos de ciudades parecidas (mismo clima y tamaño) y reajustar cuando haya 2–4 semanas de datos |

**Respuesta corta:** *"El motor no cambia: se parametriza. Cada ciudad necesita su histórico para calibrar, sus polígonos y su canal. Lo que cambiaría es la infraestructura: cola, Postgres y config por ciudad."*

## 6. Bonus del enunciado

| Bonus | Estado | Detalle |
|---|---|---|
| Memoria del agente (no reenviar dentro de una ventana configurable) | ✅ | Cooldown en SQLite, configurable con `ALERT_COOLDOWN_H` |
| Nivel de alerta diferenciado por zona según la sensibilidad del Módulo 1 | ✅ | `rain_beta` por zona: Santiago satura con 1.7 mm/h y Centro con 4.8 mm/h |
| Resumen diario (eventos del día, impacto real vs proyectado) | ❌ | Trabajo futuro: los datos necesarios ya quedan guardados en `alerts` y `notifications` |

## Limitaciones para mencionar
- **El LLM aporta redacción, no criterio.** Es una decisión deliberada, porque hay dinero en juego. El siguiente paso natural es un agente conversacional en Telegram que responda "¿por qué 97 en Santiago?" usando herramientas (motor, histórico), sin inventar cifras.
- **El tope de 97 MXN no alcanza en tormentas fuertes** en Santiago, Carretera Nacional y Santa Catarina: el ratio esperado sigue en 1.5–2.2. Ahí harían falta otras medidas (reasignar repartidores, limitar el radio de entrega o subir la tarifa de envío). Por encima de 97 no hay datos para extrapolar.
- **La simulación y el dedup:** el dedup no pone límite superior de tiempo. Al simular una fecha anterior a otra ya entregada, las zonas salen suprimidas. En producción no pasa, porque el tiempo solo avanza. Antes de cada demo se borra `data/alerts.db`.
