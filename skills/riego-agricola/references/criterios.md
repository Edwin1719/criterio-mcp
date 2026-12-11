# Criterios de decisión de riego agrícola

Cada día parte de **necesidad neta = ET₀ − lluvia efectiva**. Si necesidad neta ≤ umbral del cultivo → **NO regar**. Si > umbral → **regar lámina = necesidad neta** (redondeo a 1 mm).

Asume unidades métricas (ºC, km/h, mm). Si la consulta fue imperial, convierte antes de calcular.

---

## 1. Evapotranspiración de referencia (ET₀) — Hargreaves simplificada

ET₀ (mm/día) = 0.0023 · (T_max − T_min)^0.5 · (T_media + 17.8) · Ra

Donde:
- T_max = `temperature_2m_max` (°C)
- T_min = `temperature_2m_min` (°C)
- T_media = (T_max + T_min) / 2
- Ra = radiación extraterrestre ≈ 15 + 5 · sin(2π · (doy − 81) / 365)  [MJ/m²/día]
  - doy = día del año (1–365) derivado de `time`
  - **Aproximación práctica**: Ra ≈ 15 (trópicos) a 25 (verano templado). Usa tabla por latitud/mes si no hay datos horarios.

**Ajuste por viento** (si `wind_speed_10m_max` disponible):
- viento < 10 km/h: × 0.95
- 10–30 km/h: × 1.0
- > 30 km/h: × 1.1

**Ajuste por humedad relativa** (si `relative_humidity_2m_mean` disponible):
- HR > 80%: × 0.9
- 60–80%: × 1.0
- < 60%: × 1.1

---

## 2. Lluvia efectiva (Pe)

Pe (mm) = min(`precipitation_sum`, `precipitation_probability_max` / 100 × 10)

Regla práctica: **solo cuenta la lluvia si prob. ≥ 30% y suma ≥ 2 mm**.
- Si prob < 30% o mm < 2 → Pe = 0
- Si prob ≥ 30% y mm ≥ 2 → Pe = min(mm, 10)  (capacidad de infiltración diaria típica)

---

## 3. Umbral de riego por cultivo (mm/día)

| Cultivo (Kc medio) | Umbral (mm) | Kc ini | Kc med | Kc fin | Prof. raíces (m) |
|---|---:|---:|---:|---:|---:|
| Maíz | 3.0 | 0.3 | 1.2 | 0.6 | 1.0 |
| Tomate | 2.5 | 0.4 | 1.15 | 0.8 | 0.8 |
| Papa | 2.5 | 0.5 | 1.15 | 0.75 | 0.5 |
| Trigo/Cereal | 2.0 | 0.3 | 1.15 | 0.3 | 1.0 |
| Caña de azúcar | 4.0 | 0.4 | 1.25 | 0.75 | 1.5 |
| Café | 2.0 | 0.9 | 1.05 | 0.9 | 1.0 |
| Pastoreo/Pasto | 3.5 | 0.4 | 1.0 | 0.8 | 0.6 |
| Hortalizas de hoja | 2.0 | 0.5 | 1.0 | 0.95 | 0.3 |
| Citricos/Frutales | 2.5 | 0.6 | 0.9 | 0.65 | 1.2 |
| **Genérico (desconocido)** | **2.5** | — | — | — | — |

**Kc según etapa** (si el usuario la indica: ini/med/fin): necesidad = ET₀ × Kc_etapa − Pe.
Si no indica etapa, usa **Kc medio** de la tabla.

---

## 4. Momento del riego

| Condición | Recomendación |
|---|---|
| `temperature_2m_max` ≥ 30 °C | **Mañana** (antes 10h) — evita evaporación |
| `temperature_2m_max` < 20 °C | **Tarde** (después 16h) — evita hongos por humedad nocturna |
| viento ≥ 25 km/h | **Mañana temprano** — deriva menor |
| probabilidad lluvia tarde ≥ 50% | **Mañana** — aprovecha humedad |
| default | **Mañana** |

---

## 5. Humedad de suelo estimada (simple, para contexto)

No hay sensor → proxy por balance hídrico de 3 días:
- Día 0: 100% (capacidad de campo)
- Cada día: − (ET₀ · Kc) + Pe
- Suelo arena: −15%/día · Franco: −10%/día · Arcilla: −7%/día
- Si usuario no dice tipo → **Franco (−10%/día)**

---

## 6. Veredicto y formato

| Necesidad neta (mm) | Acción |
|---|---|
| ≤ umbral | **NO regar** · "lluvia/ET₀ cubren demanda" |
| > umbral | **SÍ regar** · lámina = necesidad neta (mm) |

**Motivo principal** (una frase): p. ej. "ET₀ 5.2 mm − lluvia 0 mm > umbral 3.0 mm (maíz)".

**Confianza** (sección 6 de `actividad-al-aire-libre/references/criterios.md`):
- Día 1-3: alta
- Día 4-7: media
- Día 8+: baja (recomienda reconfirmar)

---

## 7. Qué reportar al usuario (resumen)

- Riego hoy: SÍ/NO · X mm · momento
- Próximos 3 días: SÍ X mm / NO · motivo breve
- Tipo de suelo asumido (Franco) y etapa de cultivo (Kc medio) si no se especificaron
- Nota: "Cálculo con Hargreaves + Kc tabulado. Para precisión, usa sensor de humedad o estación local."