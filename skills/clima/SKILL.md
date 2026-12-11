---
name: clima
description: Guía para consultar y presentar el clima actual y el pronóstico de una ciudad con las herramientas del servidor Clima. Úsala cuando el usuario pregunte por el tiempo, la temperatura, la lluvia o el pronóstico de un lugar.
---

# Clima

## Elegir la herramienta
- "¿Cómo está el clima ahora?" → `clima_actual`.
- Pronóstico de los próximos días → `pronostico_diario`, con `dias` igual al periodo pedido (máximo 16).
- Nombre ambiguo (hay muchas "Santa Rosa") → `buscar_ubicacion`, y confirma cuál con el usuario antes de consultar el clima.
- Comparar ciudades → una llamada por ciudad, nunca mezcles datos de varias.
- Decidir si conviene o en qué día hacer una actividad al aire libre, o planear un viaje según el clima → sigue `skill://actividad-al-aire-libre/SKILL.md`.

## Reglas
- Si el usuario menciona un país, pásalo en `codigo_pais` (ISO de 2 letras, por ejemplo `CO`).
- Usa `unidades="metrico"` salvo que el usuario pida imperial.
- Nunca inventes valores. Si una herramienta devuelve error, díselo al usuario y propón reintentar o precisar la ciudad.
- Pasados 7 días el pronóstico es menos fiable: dilo cuando lo uses.

## Interpretar la respuesta
- Los campos usan nombres de Open-Meteo: `temperature_2m`, `apparent_temperature` (sensación térmica), `relative_humidity_2m` (%), `precipitation` (mm), `wind_speed_10m`, `is_day`.
- `wind_direction_10m` viene en grados: 0 = norte, 90 = este, 180 = sur, 270 = oeste. Conviértelo a punto cardinal.
- Las unidades exactas están en el campo `unidades` de la respuesta. Úsalas, no las supongas.

## Cómo presentar
- Responde primero lo que preguntó ("sí, lleva paraguas"), y después los detalles.
- Indica la hora local de los datos o las fechas del pronóstico.
- Menciona la sensación térmica solo si difiere de la temperatura en 3 grados o más.
- Si la probabilidad de lluvia es de 60 % o más, recomienda paraguas. Con tormenta eléctrica, recomienda evitar actividades al aire libre.
