# Criterios de puntuación diaria

Cada día parte de 10 y solo resta. Campos: `weather_code`, `precipitation_probability_max`, `precipitation_sum`, `wind_speed_10m_max`, `temperature_2m_max`, `temperature_2m_min`. Si la consulta fue imperial, convierte antes a °C, km/h y mm.

## 1. Penalizaciones generales (suman)

| Lluvia, prob. | Resta | Lluvia, mm | Resta | Viento, km/h | Resta |
|---|---|---|---|---|---|
| <20 % | 0 | <1 | 0 | <20 | 0 |
| 20 a <40 | -1 | 1 a <5 | -1 | 20 a <30 | -1 |
| 40 a <60 | -2 | 5 a 15 | -2 | 30 a <40 | -2 |
| 60 a <80 | -3 | >15 | -3 | 40 a <50 | -3 |
| >=80 | -4 | | | >=50 | -5 |

## 2. Ajustes por actividad (suman)

| Actividad | Restas |
|---|---|
| Caminata, senderismo | máx >=30 °C: -2 · mín <5 °C: -1 · lluvia >=5 mm: -1 |
| Ciclismo, running | máx >=30: -3 · 27 a <30: -1 · viento >=30: -1 |
| Picnic, evento | prob >=40 %: -2 · viento >=25: -2 |
| Playa, piscina | máx <24: -3 · 24 a <27: -1 |

## 3. Techos (mandan sobre la suma)

| Condición | Máximo |
|---|---|
| Tormenta: 95, 96, 99 | 2 |
| Chubascos violentos 82 · lluvia o llovizna helada 56, 57, 66, 67 · nevada fuerte 75, 86 | 3 |
| Viento >=60 km/h | 3 |

El puntaje nunca baja de 0.

## 4. Veredicto

8-10 Ideal · 5-7 Aceptable · 0-4 Evitar.

## 5. Qué llevar

- Impermeable o paraguas: prob >=40 % o >=1 mm.
- Agua, gorra y protector solar: máx >=28 °C.
- Capa de abrigo: mín <12 °C.
- Cortavientos: viento >=30 km/h.

## 6. Confianza

Día 1-3 alta · 4-7 media · 8+ baja (recomienda reconfirmar cerca de la fecha).

## 7. Ajuste local (tendencia, no dato)

En zonas tropicales de montaña (Eje Cafetero) la lluvia convectiva se concentra en la tarde. Si un día queda en Aceptable por lluvia, sugiere la mañana y aclara que es una tendencia general.
