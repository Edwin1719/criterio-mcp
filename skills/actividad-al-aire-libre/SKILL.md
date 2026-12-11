---
name: actividad-al-aire-libre
description: Decide si conviene y en qué día hacer una actividad al aire libre (caminata, ciclismo, running, picnic, playa) puntuando cada día del pronóstico con criterios fijos y recomendando qué llevar. Úsala cuando el usuario pregunte si salir, qué día es mejor, si cancelar un plan por el clima o a qué ciudad conviene ir.
---

# Actividad al aire libre

Convierte el pronóstico diario en una decisión concreta: qué día conviene, cuáles evitar y qué llevar.

## Flujo
1. Identifica ciudad, actividad y fechas. Si falta la ciudad o la actividad, haz una sola pregunta para obtenerlas. Si no hay fechas, usa los próximos 7 días.
2. Si el nombre de la ciudad es ambiguo, resuélvelo con `buscar_ubicacion` (ver `skill://clima/SKILL.md`).
3. Llama a `pronostico_diario` con `dias` suficientes para cubrir las fechas pedidas, contando desde hoy (máximo 16).
4. Lee `references/criterios.md` y puntúa cada día con esos criterios. No inventes umbrales ni puntajes.
5. Responde con el formato de abajo.

## Formato de respuesta
1. Primera línea: la recomendación con el mejor día y su puntaje, por ejemplo "Mejor opción: 6 dic (8/10)". Si ningún día llega a 5, dilo sin rodeos, señala el menos malo y sugiere aplazar.
2. Tabla con las columnas: Fecha, Condición, Máx/Mín, Lluvia (prob. y mm), Viento, Puntaje con veredicto, Motivo principal (pocas palabras, por ejemplo "lluvia 80 %").
3. "Qué llevar": una o dos líneas según `references/criterios.md`.
4. Una línea de confianza según el horizonte del pronóstico.

## Reglas
- Solo hay datos diarios, no por hora. No inventes horarios. Si sugieres la mañana por la tendencia de lluvias de la tarde, preséntalo como tendencia general y no como dato del pronóstico.
- Usa la fecha tal como viene del pronóstico. Añade el día de la semana solo si puedes derivarlo con certeza.
- Para comparar ciudades, haz una llamada por ciudad, puntúa todas con la misma actividad y ordénalas de mejor a peor.
- Si la actividad no está en los criterios, aplica solo los criterios generales y dilo.
