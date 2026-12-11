---
name: riego-agricola
description: Decide si regar hoy y cuánto, a partir del pronóstico y el tipo de cultivo. Usa evapotranspiración de referencia (ET₀), umbral de humedad de suelo y regla de lluvia efectiva. Úsala cuando el usuario pregunte si regar, cuánta agua aplicar o programar riegos de la semana.
---

# Riego agrícola

Convierte el pronóstico diario en una decisión de riego: **sí/no**, **lámina (mm)** y **cuándo** (mañana/tarde).

## Flujo

1. Identifica **ciudad**, **cultivo** y **fechas**. Si falta la ciudad o el cultivo, haz **una sola pregunta** para obtenerlos. Si no hay fechas, usa los **próximos 7 días**.
2. Si el nombre de la ciudad es ambiguo, resuélvelo con `buscar_ubicacion` (ver `skill://clima/SKILL.md`).
3. Llama a `pronostico_diario` con `dias` suficientes para cubrir las fechas pedidas, contando desde hoy (máximo 16).
4. Lee `references/criterios.md` y calcula la recomendación para cada día con esos criterios. **No inventes umbrales ni fórmulas**.
5. Responde con el formato de abajo.

## Formato de respuesta

1. **Primera línea**: recomendación del día consultado (o "hoy" si no se especificó), p. ej. "Riego hoy: SÍ · 6 mm · mañana (evita evaporación)". Si no hay riego: "Riego hoy: NO · lluvia esperada 8 mm".
2. **Tabla** por día consultado con columnas: Fecha, ET₀ (mm), Lluvia prob. (%), Lluvia (mm), Hum. suelo est. (%), Riego (mm), Momento, Motivo (pocas palabras).
3. **"Próximos días"**: una línea por día con "SÍ X mm" / "NO" y motivo breve.
4. **Nota de confianza**: según horizonte del pronóstico (día 1-3 alta, 4-7 media, 8+ baja).

## Reglas

- Solo hay datos diarios, no por hora. No inventes horarios. "Mañana" y "tarde" son tendencias generales.
- Usa la fecha tal como viene del pronóstico. Añade el día de la semana solo si puedes derivarlo con certeza.
- Para comparar parcelas en distinta ciudad, haz una llamada por ciudad y presenta en tabla única.
- Si el cultivo no está en los criterios, aplica solo criterios generales (ET₀ − lluvia efectiva) y dilo.
- Unidades: el servidor devuelve métrico (°C, km/h, mm). Si el usuario pide imperial, convierte **antes** de calcular.

## Datos que usa la skill

Campos del pronóstico (`pronostico_diario`):
- `temperature_2m_max`, `temperature_2m_min` → ET₀ (Hargreaves simplificada)
- `precipitation_probability_max`, `precipitation_sum` → lluvia efectiva
- `relative_humidity_2m_mean` (si está) → ajuste de humedad ambiente
- `wind_speed_10m_max` → ajuste viento en ET₀