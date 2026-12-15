# Horas para pruebas de demostración (`--simulate`)

Horas del dataset (marzo 2024) clasificadas para probar el modo simulación.

- **Pico:** 12–14 h y 19–21 h. **Valle:** el resto de 8 a 22 h.
- **mm:** lluvia de esa hora (mm/h). **mm 3h:** máximo de lluvia entre esa hora y 3 h después, que es el horizonte que mira el motor.
- **Ratio real:** órdenes / repartidores de toda la ciudad en esa hora. **Earnings:** promedio de las 14 zonas.
- **Alertas motor:** resultado de correr el motor con esa hora (`store=False`: sin guardar, sin Gemini, sin Telegram).
- En las horas "sin lluvia" no llueve ni en esa hora ni en las 3 siguientes, y no había campaña de earnings (< 65 MXN).

Cómo usarlas:

```powershell
uv run rappi-agent --simulate 2024-03-28T20 --dry-run      # Gemini, sin enviar
uv run rappi-agent --simulate 2024-03-28T20                # Gemini + Telegram real
```

```
GET  http://localhost:8000/api/zones/risk?simulate=2024-03-28T20                 # solo ver riesgo
POST http://localhost:8000/api/alerts/run?simulate=2024-03-28T20&dry_run=true    # sin enviar
POST http://localhost:8000/api/alerts/run?simulate=2024-03-28T20&dry_run=false   # envía a Telegram
```

> Dedup: si una hora ya se corrió antes (también con dry-run), sus zonas pueden salir SUPRIMIDAS.
> Usa una hora distinta para el ensayo y para la demo real, o mueve `data/alerts.db` antes de la demo.

## 1. Hora pico con lluvia (el motor alerta)

| Fecha-hora | mm | mm 3h | Ratio real | Earnings | Alertas motor | Comentario |
|---|---|---|---|---|---|---|
| `2024-03-28T20` | 10.3 | 10.3 | **2.62** | 55.8 | 14 · CRÍTICO | **Mejor caso de demo:** lluvia fuerte sin incentivo → saturación real |
| `2024-03-08T14` | 8.4 | 8.4 | **2.66** | 56.0 | 14 · CRÍTICO | Almuerzo, sin incentivo → saturación real |
| `2024-03-25T14` | 3.8 | 3.8 | **2.19** | 56.5 | 14 · CRÍTICO | Lluvia moderada: solo Santiago llega a CRÍTICO; el resto ALTO/MEDIO |
| `2024-03-12T21` | 10.3 | 10.3 | 1.10 | 93.4 | 14 · CRÍTICO | Hubo incentivo (93 MXN) y el ratio quedó sano: valida la recomendación |
| `2024-03-20T20` | 8.8 | 8.8 | 1.31 | 81.1 | 14 · CRÍTICO | Con incentivo (81 MXN) |
| `2024-03-15T13` | 6.1 | 6.1 | 1.55 | 73.4 | 14 · CRÍTICO | Con incentivo (73 MXN) |

## 2. Hora pico sin lluvia (el motor NO alerta)

| Fecha-hora | mm | mm 3h | Ratio real | Earnings | Alertas motor | Comentario |
|---|---|---|---|---|---|---|
| `2024-03-06T14` | 0 | 0 | 1.63 | 59.8 | 0 | Pico seco con más presión del mes: aun así no alerta (la regla exige lluvia) |
| `2024-03-27T13` | 0 | 0 | 1.62 | 59.9 | 0 | |
| `2024-03-16T13` | 0 | 0 | 1.61 | 60.0 | 0 | |
| `2024-03-09T13` | 0 | 0 | 1.58 | 60.7 | 0 | |
| `2024-03-18T14` | 0 | 0 | 1.58 | 62.8 | 0 | |
| `2024-03-03T13` | 0 | 0 | 1.57 | 60.4 | 0 | |

## 3. Hora valle con lluvia (depende de si la lluvia alcanza una hora pico)

| Fecha-hora | mm | mm 3h | Ratio real | Earnings | Alertas motor | Comentario |
|---|---|---|---|---|---|---|
| `2024-03-08T15` | 4.5 | 4.5 | 1.19 | 57.7 | **0** | **Caso clave:** llueve en valle y el motor no gasta (evita el error de P4) |
| `2024-03-05T18` | 5.1 | 5.1 | 1.32 | 55.8 | 1 · MEDIO | Solo una zona vulnerable en MEDIO |
| `2024-03-28T22` | 4.0 | 4.0 | 1.50 | 55.4 | 2 · MEDIO | Final de la cena: alerta acotada a 2 zonas |
| `2024-03-05T17` | 10.1 | 10.1 | 1.31 | 56.7 | 6 · CRÍTICO | La lluvia sigue hasta las 19–20 h (pico) → alerta anticipada en 6 zonas |
| `2024-03-15T11` | 3.2 | 6.1 | 0.93 | 72.3 | 14 · CRÍTICO | Valle ahora, pero el horizonte de 3 h llega al almuerzo con 6 mm |
| `2024-03-28T16` | 1.8 | 9.6 | 1.28 | 56.0 | 14 · CRÍTICO | Lluvia ligera ahora, fuerte en las 3 h siguientes (preparación) |

## 4. Hora valle sin lluvia (el motor NO alerta)

| Fecha-hora | mm | mm 3h | Ratio real | Earnings | Alertas motor | Comentario |
|---|---|---|---|---|---|---|
| `2024-03-29T09` | 0 | 0 | 0.56 | 55.6 | 0 | Mañana con sobre-oferta: no hay nada que hacer |
| `2024-03-10T09` | 0 | 0 | 0.57 | 55.0 | 0 | |
| `2024-03-08T08` | 0 | 0 | 0.57 | 55.1 | 0 | |
| `2024-03-09T09` | 0 | 0 | 0.58 | 54.4 | 0 | |
| `2024-03-12T08` | 0 | 0 | 0.58 | 54.3 | 0 | |
| `2024-03-01T09` | 0 | 0 | 0.58 | 54.6 | 0 | |

## Guion sugerido para la demo

1. `2024-03-29T09` (valle seco) → 0 alertas: no se envía nada.
2. `2024-03-08T15` (valle con lluvia) → 0 alertas: llueve, pero no es hora de demanda; no se gasta.
3. `2024-03-28T20` (pico con lluvia) → mensaje real de Gemini en Telegram.
4. Repetir `2024-03-28T20` → SUPRIMIDA por dedup (no hay spam).
