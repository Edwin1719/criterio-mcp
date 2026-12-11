# Criterios de ventana de construcción

Cada día se evalúa por **faena**. Una faena es **VIABLE** si **todos** sus criterios duros se cumplen.
Si falla alguno → **NO VIABLE** (riesgo alto). Si todos pasan pero hay avisos → **VIABLE con riesgo medio**.
Criterios duros = seguridad / calidad irrecuperable. Avisos = calidad recuperable o coste extra.

Asume unidades métricas (ºC, km/h, mm, %). Si la consulta fue imperial, convierte antes de calcular.

---

## 1. Criterios generales (aplican a TODAS las faenas)

| Parámetro | Duro (NO VIABLE si falla) | Aviso (riesgo medio si falla) |
|---|---|---|
| Temp. máx | > 35 °C | > 30 °C |
| Temp. mín | < 5 °C | < 10 °C |
| Lluvia prob. | ≥ 60% | ≥ 30% |
| Lluvia mm | ≥ 5 mm | ≥ 1 mm |
| Viento máx | ≥ 50 km/h | ≥ 30 km/h |
| HR media | > 90% | > 80% |
| Weather code | Tormenta (95,96,99), Nieve (71,73,75,77,85,86), Niebla densa (45,48) | Lluvias débiles (51,53,55,56,57,61,63,65,66,67,80,81,82) |

**Regla de tormenta/nieve/niebla**: weather_code en {95,96,99,71,73,75,77,85,86,45,48} → **NO VIABLE** para cualquier faena exterior.

---

## 2. Criterios por faena (suman a los generales)

### 2.1 Hormigón / Concreto (vaciado, curado inicial 24h)

| Parámetro | Duro | Aviso |
|---|---|---|
| Temp. máx | > 30 °C (evaporación rápida) | > 25 °C |
| Temp. mín | < 5 °C (riesgo helada) | < 10 °C |
| Lluvia prob. | ≥ 30% (lavado superficie) | ≥ 15% |
| Viento máx | ≥ 30 km/h (evaporación + polvo) | ≥ 20 km/h |
| HR media | < 40% (fisuras plásticas) | < 50% |

**Medidas si VIABLE con avisos**: aditivos retardantes/aceleradores, lonas, curado húmedo, barreras viento.

### 2.2 Pintura / Revestimientos / Impermeabilización (secado 4-8h)

| Parámetro | Duro | Aviso |
|---|---|---|
| Temp. máx | > 35 °C (ampollas) | > 30 °C |
| Temp. mín | < 10 °C (no cura) | < 15 °C |
| Lluvia prob. | ≥ 20% (lavado) | ≥ 10% |
| HR media | > 80% (no seca) | > 70% |
| Viento máx | ≥ 40 km/h (polvo, secado desigual) | ≥ 25 km/h |
| Rocío | — | HR noche > 85% (condensación) |

**Medidas**: pintar mañana, evitar tarde si HR nocturna alta, usar productos "baja temp / alta HR".

### 2.3 Techumbre / Cubierta / Tejas / Membranas (montaje en seco)

| Parámetro | Duro | Aviso |
|---|---|---|
| Lluvia prob. | ≥ 15% (filtraciones) | ≥ 10% |
| Viento máx | ≥ 40 km/h (vuelco paneles, seguridad) | ≥ 25 km/h |
| Temp. máx | > 35 °C (dilatación, quemaduras) | > 30 °C |
| HR media | — | > 80% (condensación bajo membrana) |

**Medidas**: anclar todo, no subir paneles si viento > 25, lonas de emergencia.

### 2.4 Excavación / Movimiento tierras / Zanjas (estabilidad taludes)

| Parámetro | Duro | Aviso |
|---|---|---|
| Lluvia mm (día + anterior) | ≥ 10 mm (colapso, barros) | ≥ 5 mm |
| Lluvia prob. | ≥ 50% | ≥ 30% |
| Viento máx | — | ≥ 40 km/h (polvo) |
| Temp. mín | < 0 °C (suelo helado) | < 5 °C |

**Medidas**: entibaciones, bombeo, no abrir zanjas si lluvia > 5 mm prevista.

### 2.5 Albañilería / Mampostería / Bloques (fraguado mortero 24h)

| Parámetro | Duro | Aviso |
|---|---|---|
| Temp. máx | > 30 °C (secado rápido, baja resistencia) | > 25 °C |
| Temp. mín | < 5 °C (helada mortero) | < 10 °C |
| Lluvia prob. | ≥ 40% (lavado juntas) | ≥ 20% |
| HR media | < 40% (succión ladrillo) | < 50% |
| Viento máx | ≥ 30 km/h | ≥ 20 km/h |

**Medidas**: humedecer ladrillos, aditivos retención agua, proteger muros.

### 2.6 Grúas / Izado / Trabajos en altura (seguridad)

| Parámetro | Duro | Aviso |
|---|---|---|
| Viento máx | ≥ 45 km/h (prohibido izar) | ≥ 30 km/h |
| Lluvia prob. | ≥ 60% (visibilidad, resbalones) | ≥ 30% |
| Weather code | Tormenta, niebla densa, nieve | Lluvia débil |
| Temp. máx | — | > 35 °C (fatiga operario) |

**Medidas**: anemómetro en grúa, plan de izado con límites viento, no izar si rachas > 45.

---

## 3. Tabla resumen de umbrales duros por faena

| Faena | T_max | T_min | Lluv_% | Lluv_mm | Viento | HR | WX_codes_duros |
|---|---:|---:|---:|---:|---:|---:|---|
| **General** | >35 | <5 | ≥60 | ≥5 | ≥50 | >90 | 95,96,99,71,73,75,77,85,86,45,48 |
| **Hormigón** | >30 | <5 | ≥30 | — | ≥30 | <40 | + generales |
| **Pintura** | >35 | <10 | ≥20 | — | ≥40 | >80 | + generales |
| **Techumbre** | >35 | — | ≥15 | — | ≥40 | — | + generales |
| **Excavación** | — | <0 | ≥50 | ≥10 | — | — | + generales |
| **Albañilería** | >30 | <5 | ≥40 | — | ≥30 | <40 | + generales |
| **Grúas/Altura** | — | — | ≥60 | — | ≥45 | — | + generales |

"—" = sin criterio duro adicional (usa general).

---

## 4. Evaluación compuesta (algoritmo)

Para cada día y faena:
1. **Chequeo general duro**: si falla → NO VIABLE (motivo = general).
2. **Chequeo faena duro**: si falla → NO VIABLE (motivo = faena).
3. **Chequeo avisos**: cuenta avisos generales + faena.
   - 0 avisos → VIABLE · riesgo **bajo**
   - 1-2 avisos → VIABLE · riesgo **medio**
   - ≥3 avisos → VIABLE · riesgo **alto** (recomienda postergar)
4. **Motivo principal**: el primer criterio duro fallado, o el aviso más severo.
5. **Medidas**: según tabla de la faena.

---

## 5. Veredicto y formato

| Viable | Riesgo | Etiqueta |
|---|---|---|
| SÍ | bajo | **VIABLE · riesgo bajo** |
| SÍ | medio | **VIABLE · riesgo medio** |
| SÍ | alto | **VIABLE · riesgo alto** |
| NO | — | **NO VIABLE** |

**Motivo principal** (una frase): p. ej. "viento 48 km/h > 45 (grúas)", "lluvia 60% > 30% (hormigón)", "tormenta (wx 95)".

**Confianza** (igual que `actividad-al-aire-libre`):
- Día 1-3: alta
- Día 4-7: media
- Día 8+: baja (recomienda reconfirmar)

---

## 6. Qué reportar al usuario (resumen)

- Mejor día: fecha · VIABLE/NO VIABLE · riesgo · motivo
- Tabla completa por día/faena
- Medidas recomendadas si riesgo medio/alto
- Nota: "Criterios basados en normas UNE-EN 13670, 1504, ISO 12944 y práctica de seguridad. Para obra crítica, consulta parte meteorológico oficial."