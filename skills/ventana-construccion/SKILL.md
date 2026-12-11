---
name: ventana-construccion
description: Identifica días aptos para obras al aire libre (hormigón, pintura, techumbre, excavación, movimiento tierras). Evalúa temperatura, lluvia, viento y humedad según tipo de faena. Úsala cuando el usuario pregunte qué día concretar, pintar, techar o excavar.
---

# Ventana de construcción

Convierte el pronóstico diario en una decisión de obra: **qué día**, **qué faena**, **riesgo** y **medidas**.

## Flujo

1. Identifica **ciudad**, **tipo de faena** y **fechas**. Si falta la ciudad o la faena, haz **una sola pregunta** para obtenerlos. Si no hay fechas, usa los **próximos 7 días**.
2. Si el nombre de la ciudad es ambiguo, resuélvelo con `buscar_ubicacion` (ver `skill://clima/SKILL.md`).
3. Llama a `pronostico_diario` con `dias` suficientes para cubrir las fechas pedidas, contando desde hoy (máximo 16).
4. Lee `references/criterios.md` y evalúa cada día para la faena pedida. **No inventes umbrales ni reglas**.
5. Responde con el formato de abajo.

## Formato de respuesta

1. **Primera línea**: recomendación del mejor día para la faena, p. ej. "Mejor día para hormigón: 15 jun (VIABLE · riesgo bajo)". Si ningún día es viable: "Ningún día viable para hormigón esta semana · menos malo: 16 jun (riesgo: lluvia 70%)".
2. **Tabla** por día consultado con columnas: Fecha, Faena, Temp Máx/Mín (°C), Lluvia prob./mm, Viento máx (km/h), HR media (%), Viable (SÍ/NO), Riesgo (bajo/medio/alto), Motivo principal, Medidas.
3. **"Próximos días viables"**: lista de días con "VIABLE" y motivo breve.
4. **Nota de confianza**: según horizonte del pronóstico (día 1-3 alta, 4-7 media, 8+ baja).

## Reglas

- Solo hay datos diarios, no por hora. No inventes horarios. "Mañana" y "tarde" son tendencias generales.
- Usa la fecha tal como viene del pronóstico. Añade el día de la semana solo si puedes derivarlo con certeza.
- Para comparar ciudades, haz una llamada por ciudad y presenta en tabla única.
- Si la faena no está en los criterios, aplica solo criterios generales (temp 5-35°C, sin lluvia, viento <30 km/h, HR <85%) y dilo.
- Unidades: el servidor devuelve métrico (°C, km/h, mm). Si el usuario pide imperial, convierte **antes** de evaluar.

## Datos que usa la skill

Campos del pronóstico (`pronostico_diario`):
- `temperature_2m_max`, `temperature_2m_min` → rango de trabajo
- `precipitation_probability_max`, `precipitation_sum` → riesgo lluvia
- `wind_speed_10m_max` → riesgo viento (grúas, andamios, secado)
- `relative_humidity_2m_mean` (si está) → secado pintura/hormigón
- `weather_code` → tormentas, nieve, niebla