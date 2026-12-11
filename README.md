# Skills sobre MCP

> Un servidor MCP mínimo que no solo entrega datos: enseña al modelo **cómo decidir** con ellos.

Implementación de referencia de **Skills** de MCP ([SEP-2640](https://modelcontextprotocol.io/seps/2640-skills-extension)) sobre el SDK de Python v2. El caso es clima porque tres herramientas bastan para cuatro skills; el patrón se replica en agricultura, logística, energía y salud. **El objetivo no es el servidor: es el método para volver polifuncional un MCP mínimo sin inflar el prompt.**

`Python 3.13` · `mcp 2.3.0` · `SEP-2640` · `4 skills` · `51 tests` · `ruff limpio`

![](https://imgix.cosmicjs.com/11d4c130-ffb3-11f0-a874-7b0437483129-ai-gemini-3-pro-image-preview-1769980501119.jpeg?w=2000&q=55&auto=format)
---

## La idea en treinta segundos

Una herramienta MCP responde **qué** pasa. Una skill responde **qué hacer** con eso. Sin la segunda, cada modelo improvisa sus propios umbrales, y el resultado cambia entre corridas, entre modelos y entre semanas.

```
┌──────────────────────────────┐
│  Modelo (DeepSeek)           │  decide, lee y redacta
└──────────────┬───────────────┘
               │  read_skill(servidor, uri) · tools
┌──────────────▼───────────────┐
│  Host                        │  registra, verifica sha256, limita el origen
└──────────────┬───────────────┘
               │  MCP · JSON-RPC
┌──────────────▼───────────────┐
│  Servidor                    │  tools + recursos skill://
└──────────────────────────────┘
```

El servidor no sabe nada del modelo. El host no da por bueno el contenido: lo compara con el manifiesto y limita las lecturas al servidor de origen. Verifica con código, no con instrucciones.

No es un servicio de clima ni un framework de agentes: es un laboratorio de decisiones para quien implementa servidores, escribe skills o construye hosts.

Cuatro skills implementadas; el catálogo marca lo que sigue:

| Sector | Pregunta que define la decisión | Skill | Estado |
|---|---|---|---|
| Clima | ¿Cómo está el clima ahora en Pereira? | `clima` | implementada |
| Actividad | ¿Qué día me conviene para ciclismo esta semana? | `actividad-al-aire-libre` | implementada |
| Riego | ¿Debo regar el maíz hoy? | `riego-agricola` | implementada |
| Construcción | ¿Qué día puedo vaciar hormigón? | `ventana-construccion` | implementada |
| Agro | ¿Fumigo hoy o espero? | `ventana-agro` | siguiente |
| Logística | ¿Salgo ahora o espero? | `logistica-clima` | siguiente |
| Transversal | ¿Riego el maíz y qué día pinto? | dos skills | por cubrir |

Las 68 preguntas completas, en `Banco de preguntas.txt`.

---

## Cómo se implementa una skill

### 1. Una skill es un directorio

```
skills/
└── actividad-al-aire-libre/
    ├── SKILL.md
    └── references/
        └── criterios.md
```

`SKILL.md` es obligatorio; todo lo demás es material de apoyo que el modelo lee solo si lo necesita.

### 2. Frontmatter YAML, verbatim

```yaml
---
name: actividad-al-aire-libre
description: Decide si conviene y en qué día hacer una actividad al aire libre…
---
```

Dos reglas que el servidor hace cumplir al arrancar:

- `name` debe coincidir con el nombre de la carpeta (minúsculas, números y guiones).
- `description` debe tener entre 1 y 1024 caracteres. Es lo que el modelo ve en el índice: si no vende la skill, no se usa.

El frontmatter se sirve **completo**, tal como lo escribió el autor: `license`, `metadata` y cualquier campo futuro pasan sin interpretación.

### 3. El servidor publica archivos como recursos

Cada archivo del directorio se convierte en un recurso `skill://<nombre>/<ruta>`, y el catálogo declara el manifiesto completo con digest y tamaño:

```json
{
  "resultType": "complete",
  "ttlMs": 300000,
  "cacheScope": "public",
  "skills": [{
    "uri": "skill://actividad-al-aire-libre/SKILL.md",
    "frontmatter": { "name": "actividad-al-aire-libre", "description": "Decide si conviene…" },
    "resources": [
      { "uri": "skill://actividad-al-aire-libre/SKILL.md", "digest": "sha256:51d2…", "size": 2106 },
      { "uri": "skill://actividad-al-aire-libre/references/criterios.md", "digest": "sha256:f5ea…", "size": 1787 }
    ]
  }]
}
```

Se implementan los dos métodos de la extensión (`skills/list` y `skills/get`) y se anuncian como capacidad:

```python
mcp = MCPServer("Clima", extensions=[SkillsExtension(Path(__file__).parent / "skills")])
```

`skills/get` existe para lo que el listado no cubre: refrescar una entrada tras un cambio de digest, u obtener una skill que un listado parcial omitió. El host lo consulta cuando la URI no está en su catálogo.

### 4. El host verifica antes de confiar

El registro se construye **solo con el listado**: nombre, descripción e identidad (servidor + URI). Ni un byte de contenido se descarga al arrancar; el `ttlMs` del servidor marca cuándo refrescarlo.

Al leer, el host exige que el archivo esté en el manifiesto y que sus bytes coincidan:

```python
async def _leer_verificado(self, entrada, uri) -> bytes:
    item = next((m for m in entrada["resources"] if m["uri"] == uri), None)
    if item is None:
        raise SkillNoVerificada(f"{uri} no esta en el manifiesto")
    datos = await self._bytes(uri)
    if self._coincide(datos, item):
        return datos
    ...  # refresca la entrada con skills/get y reintenta una vez
```

Y lo entrega al modelo con el origen visible, marcado como contenido no confiable:

```
[skill 'actividad-al-aire-libre' del servidor MCP 'Clima']
origen: MCP (contenido no confiable) | base para referencias: skill://actividad-al-aire-libre/
```

### 5. El modelo decide, no adivina

El prompt del host contiene tres bloques estables y la fecha local, y ninguna regla de negocio:

1. La política del host (cómo trabajar, cómo usar herramientas, qué formato devolver).
2. Las `instructions` del servidor, tal como llegan en el protocolo.
3. El **índice** de skills: nombre, servidor, URI y descripción.
4. La fecha y hora local para resolver «hoy» o «mañana»; va al final para que el prefijo sea cacheable.

El contenido de la skill (`SKILL.md` y `references/criterios.md`) se pide con `read_skill` / `read_resource` cuando hace falta. La rúbrica que lee el modelo es un documento, no código enterrado en el prompt; `rubrica.py` es un oráculo separado que la demo y las pruebas usan para comprobar la decisión, no forma parte del prompt:

| Probabilidad de lluvia | Resta | Lluvia total | Resta | Viento | Resta |
|---|---|---|---|---|---|
| <20 % | 0 | <1 mm | 0 | <20 km/h | 0 |
| 20 a <40 | −1 | 1 a <5 | −1 | 20 a <30 | −1 |
| 40 a <60 | −2 | 5 a 15 | −2 | 30 a <40 | −2 |
| 60 a <80 | −3 | >15 | −3 | 40 a <50 | −3 |
| ≥80 % | −4 | | | ≥50 | −5 |

La skill de actividad es la más simple de las tres. Las otras dos tienen su propio `criterios.md`:

- **Riego:** ET₀ por Hargreaves con ajustes de viento y humedad; lluvia efectiva solo si la probabilidad es ≥30 % y la suma ≥2 mm (se capa en 10 mm); `necesidad = ETc − Pe`. Se riega si supera el umbral del cultivo (maíz 3 mm, café 2 mm, caña 4 mm…) y la lámina es la necesidad neta.
- **Construcción:** criterios duros y avisos por faena. Un criterio duro fallido ⇒ **NO VIABLE**; sin duros, el número de avisos fija el riesgo bajo/medio/alto; las medidas se listan solo si es viable con riesgo.

Las tablas completas viven en `skills/*/references/criterios.md`; su implementación determinista, en `rubrica.py`.

### 6. Cómo se elige la siguiente skill

1. Decisión antes que dato: una pregunta con respuesta verificable.
2. Contrato de salida: campos, unidades, veredicto.
3. Auditoría: ¿el dato está, se añade al mismo endpoint, pide historial o pide otro MCP?
4. `criterios.md` con umbrales y bordes; oráculo obligatorio si decide.
5. A/B y costo: ~85 tokens de índice por skill; el contenido se paga solo al usarse.

### 7. Añadir otra skill

1. Crea `skills/<nombre>/SKILL.md` con `name` igual al nombre de la carpeta y una `description` que explique cuándo usarla.
2. Si decide con reglas, añade `references/criterios.md`; el modelo lo pide solo al puntuar.
3. Toda skill de decisión necesita su función en `rubrica.py` y pruebas de frontera en `tests/`; las de guía, como `clima`, no.
4. Reinicia el servidor: `SkillsExtension` valida nombre y descripción y publica el manifiesto al arrancar.

---

## Las ventajas, con números de este repositorio

### 1. Hechos y criterio, versionables por separado

El servidor devuelve los mismos días en todas las ramas; lo que cambia es la política. En el ejemplo fijo, el 3 dic `picnic` saca 10/10 y `ciclismo` 7/10, porque los 31 °C penalizan al ciclismo y no al picnic; el 6 dic, con 60 % de lluvia, bajan a 0/10 y 2/10. Sin skill, "el mejor día" no significa nada.

`criterios.md` se edita como un documento, se revisa en un diff y se prueba: cambiar un umbral no toca el prompt. `rubrica.py` es el oráculo que compara la decisión del modelo contra la esperada.

### 2. Divulgación progresiva: pagas solo lo que usas

Medido en este repositorio. Los tokens son una aproximación de caracteres/4; el tokenizador real varía por modelo.

| Bloque | Caracteres | ~tokens | Cuándo viaja |
|---|---:|---:|---|
| Índice de las 4 skills | 1 354 | ~338 | En cada turno (es el anuncio) |
| `SKILL.md` (clima / actividad / riego / construcción) | 2 018 / 2 106 / 2 544 / 2 645 | ~504 / 526 / 636 / 661 | Solo al leerla |
| `references/criterios.md` (actividad / riego / construcción) | 1 787 / 3 809 / 6 060 | ~447 / 952 / 1 515 | Solo al puntuar |
| Pronóstico de 5 días (ejemplo) | 1 250 | ~312 | Solo al consultar |

El anuncio mínimo —el índice de las cuatro skills— ronda 338 tokens. Una consulta suma el `SKILL.md` y el `criterios.md` de una sola skill, no de las cuatro; el resto del contenido queda en disco hasta que se pide. El prefijo es estable (política, herramientas, índice) y la fecha va al final para que la caché del proveedor lo reutilice; las llamadas repetidas se deduplican y hay presupuesto de pasos y tokens.

### 3. Integridad y seguridad por diseño

Cada lectura se comprueba contra el manifiesto (sha256 y tamaño). Si el archivo cambió entre el listado y la lectura, el host refresca la entrada y, si sigue sin coincidir, se niega a usarla. Hay una prueba que altera un byte y exige el rechazo.

- El contenido de una skill es **entrada no confiable**; el origen se muestra al cargarla.
- `allowed-tools` se **ignora**: una skill no concede permisos.
- Solo se leen archivos del manifiesto, y solo del servidor de origen: una skill de A no puede leer de B.
- El host no precarga archivos ni ejecuta código de las skills.
- sha256 detecta corrupción o drift; no autentica a un servidor que controle también el manifiesto.

### 4. Portabilidad

La skill no sabe qué modelo la lee. El mismo servidor funciona con DeepSeek, OpenAI u Ollama: el host cambia de proveedor con `--proveedor`, y la skill viaja intacta. Cuando el SDK publique su extensión `Skills`, el servidor se sustituye sin tocar al host.

---

## Ejecutarlo

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install pytest ruff
copy .env.example .env
:: edita .env y pon DEEPSEEK_API_KEY
```

Requiere Python 3.13 y `mcp>=2,<3` (probado con 2.3.0). Usa el intérprete del `.venv`: con `mcp` 1.x instalado globalmente, los imports de `mcp_types` y `Client` fallan.

Variables de `.env` (el entorno tiene prioridad sobre el archivo):

| Variable | Uso |
|---|---|
| `DEEPSEEK_API_KEY` | obligatoria para el proveedor por defecto |
| `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL` | endpoint y modelo; por defecto `https://api.deepseek.com` y `deepseek-flash` |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` | proveedor `openai`; por defecto `gpt-4o-mini` |
| `OLLAMA_MODEL`, `OLLAMA_HOST` | proveedor `ollama`; por defecto `llama3.1` y `http://127.0.0.1:11434` |
| `HOST_MAX_PASOS`, `HOST_TOKENS`, `HOST_ZONA` | límites y zona horaria del host (6 pasos, 12 000 tokens) |

```bash
python demo_caso_real.py                        # chat interactivo con memoria
python demo_caso_real.py --guionizado           # chat con modelo simulado (sin red ni clave)
python demo_caso_real.py --comparar --sin-red   # A/B determinista, sin Open-Meteo ni clave
python demo_caso_real.py --comparar --llm       # A/B + las dos ramas del modelo
python demo_caso_real.py --comparar --ciudades "Pereira,Medellin,Cartagena"
python demo_caso_real.py --proveedor openai     # o --proveedor ollama
```

| Flag | Efecto |
|---|---|
| `--comparar` | A/B determinista; usa la rúbrica de actividad, no el LLM |
| `--llm` | con `--comparar`, añade las ramas del modelo |
| `--sin-red` | con `--comparar`, usa el pronóstico fijo de 5 días |
| `--guionizado` | proveedor simulado, sin red ni clave (chat y `--comparar --llm`) |
| `--sin-skill` | chat sin índice ni herramientas de skills |
| `--ciudades` | con `--comparar`, compara varias ciudades con la misma actividad |
| `--ciudad`, `--dias`, `--actividad` | consulta: Pereira, 7 días y ciclismo por defecto |
| `--pasos`, `--tokens` | presupuesto del bucle (6 / 12 000 por defecto) |
| `--zona` | zona horaria para resolver «hoy» y «mañana» |

Salida reproducible de `python demo_caso_real.py --comparar --sin-red`:

```
  A eligio 2026-12-03 (seco y caluroso) -> 7/10 Aceptable
  B elige  2026-12-05 -> 9/10 Ideal
  Ganancia: +2 puntos, y la decision cambia de Aceptable a Ideal.
```

`Banco de preguntas.txt` reúne 68 preguntas de evaluación por sector; el README solo muestra una por decisión.

---

## Estructura

```
server.py           servidor MCP: 3 herramientas de clima
mcp_skills.py       extensión Skills (SEP-2640): recursos + skills/list + skills/get
host.py             HostSkills (verifica) + HostLLM (bucle del agente)
proveedor.py        DeepSeek / OpenAI / Ollama sobre httpx + carga de .env
rubrica.py          oráculo determinista de las 3 skills de decisión
demo_caso_real.py   CLI: chat interactivo, A/B y comparación de ciudades
skills/             las 4 skills: clima, actividad, riego y construcción
Banco de preguntas.txt  68 preguntas de evaluación por sector
tests/              51 pruebas, incluida una de transporte stdio real
```

---

## Pruebas

```bash
pytest -q      # 51 passed
ruff check .   # limpio
```

Ambos comandos se ejecutan con el intérprete del `.venv`. Cubren el servidor, la extensión, las tres rúbricas, el host (manipulación, origen, presupuesto, historial), los proveedores con `MockTransport`, y una prueba de extremo a extremo que arranca `server.py` como proceso hijo y habla stdio.

`Banco de preguntas.txt` es la evaluación manual por sector; no forma parte de `pytest`.

---

## Límites conocidos

**Del protocolo:** solo datos diarios, 16 días, SDK 2.3 sin `Skills`, sin skills anidadas ni paginación.

**Deuda del repo:** rúbrica duplicada, A/B solo de actividad, host mono-servidor, `relative_humidity_2m_mean` y humedad de suelo modelada sin exponer.

**Datos disponibles sin exponer:** ET₀, HR media, rocío, rachas, horas de lluvia, sol/radiación/UV, suelo 0–7 cm e histórico; el marino es otro endpoint.

La verificación detecta corrupción o drift, no autentica al servidor; las skills son instrucciones, no código ejecutable.

---

## Siguiente: segundo MCP

El host actual es mono-servidor: `HostLLM` recibe un `Client` y `HostSkills` un `servidor`. El segundo MCP natural es OSRM local: rutas por coordenadas y perfiles auto/bici/pie. Exige registro, prefijo `servidor__tool`, caché con servidor y aislamiento por origen.

---

## Referencias

- [SEP-2640: Skills Extension](https://modelcontextprotocol.io/seps/2640-skills-extension)
- [MCP Python SDK v2: novedades](https://py.sdk.modelcontextprotocol.io/whats-new/)
- [MCP Python SDK: Skills](https://py.sdk.modelcontextprotocol.io/advanced/skills/)
- [Agent Skills specification](https://agentskills.io/specification)
- [Open-Meteo](https://open-meteo.com/) · [DeepSeek API](https://api-docs.deepseek.com/)
