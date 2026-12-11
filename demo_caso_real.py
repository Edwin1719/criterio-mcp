"""Caso real: la misma pregunta, los mismos datos, con y sin skill.

No recorre el protocolo: responde una pregunta concreta dos veces y compara.

  A) Host que NO lee la skill: solo ve tools/list y los esquemas de las herramientas.
     Hace lo unico que puede: volcar los datos y elegir "el dia mas seco y caluroso".

  B) Host que SI lee la skill: descubre la extension, pide skills/list, lee
     skill://actividad-al-aire-libre/SKILL.md y references/criterios.md, y aplica
     la rubrica dia por dia. Aqui la rubrica se ejecuta en codigo (rubrica.py) para
     que el veredicto sea auditable; un modelo haria lo mismo leyendo la skill.

Al final: que cambio, y como la misma prevision da decisiones distintas segun la
actividad y la ciudad.

Uso (entorno MCP):
    python demo_caso_real.py                          # chat: espera tu consulta (DeepSeek, .env)
    python demo_caso_real.py --guionizado             # chat simulado, sin red ni clave
    python demo_caso_real.py --sin-skill              # chat sin skills (modo A)
    python demo_caso_real.py --comparar               # A/B determinista con pregunta fija
    python demo_caso_real.py --comparar --sin-red     # A/B con ejemplo fijo, sin Internet
    python demo_caso_real.py --comparar --llm         # A/B + las dos ramas del modelo
"""

import argparse
import asyncio
import logging
import os
import sys

from mcp import Client

import rubrica
import server
from host import HostLLM, HostSkills
from proveedor import (
    Llamada,
    ProveedorError,
    ProveedorGuionizado,
    Respuesta,
    cargar_env,
    crear_proveedor,
)

ANCHO = 78
CABECERA = f"  {'Fecha':<11}{'Condicion':<22}{'Max/Min':>10}{'Lluvia':>13}{'Viento':>9}"
RAYA = "  " + "-" * 65

for _nombre in ("httpx", "httpcore", "mcp"):
    logging.getLogger(_nombre).setLevel(logging.WARNING)


def _dia(fecha, condicion, codigo, tmax, tmin, mm, prob, viento):
    return {"time": fecha, "condicion": condicion, "weather_code": codigo, "temperature_2m_max": tmax,
            "temperature_2m_min": tmin, "precipitation_sum": mm, "precipitation_probability_max": prob,
            "wind_speed_10m_max": viento}


# Prevision de ejemplo para --sin-red: mezcla de dias buenos, malos y una tormenta.
EJEMPLO = {
    "ubicacion": "Pereira, Risaralda, Colombia (ejemplo)",
    "unidades": {"temperature_2m_max": "°C", "precipitation_sum": "mm", "wind_speed_10m_max": "km/h"},
    "dias": [
        _dia("2026-12-03", "Mayormente despejado", 1, 31, 21, 0.0, 10, 12),
        _dia("2026-12-04", "Parcialmente nublado", 2, 27, 19, 1.2, 35, 18),
        _dia("2026-12-05", "Nublado", 3, 26, 18, 0.0, 15, 22),
        _dia("2026-12-06", "Lluvia ligera", 61, 24, 17, 6.0, 60, 35),
        _dia("2026-12-07", "Tormenta eléctrica", 95, 23, 16, 20.0, 90, 55),
    ],
}


def titulo(texto: str) -> None:
    print(f"\n{'=' * ANCHO}\n{texto}\n{'=' * ANCHO}")


def linea(texto: str = "") -> None:
    print(f"  {texto}")


async def traer(cliente: Client, ciudad: str, dias: int) -> dict:
    r = await cliente.call_tool("pronostico_diario", {"ciudad": ciudad, "dias": dias})
    return r.structured_content


def fila_datos(d: dict) -> str:
    temp = f"{d['temperature_2m_max']:.0f}/{d['temperature_2m_min']:.0f}"
    lluvia = f"{d['precipitation_probability_max']:.0f}%/{d['precipitation_sum']:.1f}"
    return f"  {d['time']:<11}{d['condicion']:<22}{temp:>10}{lluvia:>13}{d['wind_speed_10m_max']:>9.0f}"


def tabla_datos(dias: list[dict], unidades: dict) -> None:
    print(CABECERA)
    print(RAYA)
    for d in dias:
        print(fila_datos(d))
    print(f"  unidades: {unidades}")


def plan(mejor: dict, dias: list[dict]) -> tuple[str, int]:
    """Que llevar (texto) y posicion del dia en el pronostico (1 = hoy)."""
    cosas = rubrica.que_llevar(mejor["datos"])
    return (", ".join(cosas) if cosas else "nada especial"), [d["time"] for d in dias].index(mejor["fecha"]) + 1


def sin_skill(dias: list[dict], unidades: dict, actividad: str) -> dict:
    """Lo unico que un host puede hacer sin instrucciones de dominio."""
    linea("El host conoce 3 herramientas, pero ninguna le dice COMO decidir. Respuesta tipica:")
    print()
    tabla_datos(dias, unidades)
    print()
    ingenua = min(dias, key=lambda d: (d["precipitation_sum"], -d["temperature_2m_max"]))
    ev = rubrica.evaluar(ingenua, actividad)
    linea(f"Eleccion sin criterios ('el dia mas seco y caluroso'): {ingenua['time']} "
          f"-> {ev['puntaje']}/10 {ev['veredicto']}")
    print()
    linea("Lo que NO hace, porque nadie se lo pidio:")
    for falta in (
        "no puntua: no hay umbrales ni techos",
        "no distingue actividad (ciclismo y playa penalizan cosas distintas)",
        "no descarta dias con tormenta",
        "no dice que llevar ni como presentar la respuesta",
        "no advierte que la confianza baja a partir del dia 4",
    ):
        linea(f"  - {falta}")
    return ingenua


async def con_skill(cliente: Client, dias: list[dict], actividad: str) -> dict:
    """El host descubre la skill por MCP y la aplica."""
    host = HostSkills(cliente, "Clima")
    skills = await host.catalogo()
    linea(f"skills/list -> {len(skills)} skills (solo indice: ni un byte de contenido)")
    linea(f"catalogo: {(await host.indice()).splitlines()[0][:104]}...")

    skill = await host.leer_skill("skill://actividad-al-aire-libre/SKILL.md")
    linea(f"lee SKILL.md verificado ({len(skill['contenido'].splitlines())} lineas, "
          f"{len(skill['recursos'])} archivos en el manifiesto); base {skill['base']}/")

    criterios = await host.leer_recurso(f"{skill['base']}/references/criterios.md")
    linea(f"lee references/criterios.md verificado ({len(criterios['texto'].splitlines())} lineas): "
          "umbrales, techos, veredicto")
    print()

    evaluados = [rubrica.evaluar(d, actividad) for d in dias]
    print(f"{CABECERA}  {'Puntaje':<15}Motivo")
    print(f"{RAYA}  {'-' * 21}")
    for e, d in zip(evaluados, dias):
        punt = f"{e['puntaje']}/10 {e['veredicto']}"
        print(f"{fila_datos(d)}  {punt:<15}{e['motivo']}")

    mejor = max(evaluados, key=lambda e: e["puntaje"])
    orden = sorted(evaluados, key=lambda e: -e["puntaje"])
    alternativa = next((e for e in orden if e["fecha"] != mejor["fecha"]), None)

    print()
    if mejor["puntaje"] >= 5:
        linea(f"Mejor opcion: {mejor['fecha']} ({mejor['puntaje']}/10, {mejor['veredicto']}) para {actividad}")
        if alternativa:
            linea(f"Alternativa: {alternativa['fecha']} ({alternativa['puntaje']}/10, {alternativa['veredicto']})")
    else:
        linea(f"Ningun dia llega a 5. El menos malo: {mejor['fecha']} ({mejor['puntaje']}/10). Aplaza el plan.")
    equipo, indice = plan(mejor, dias)
    linea(f"Que llevar: {equipo}")
    linea(f"Confianza: {rubrica.confianza(indice)} (dia {indice} del pronostico)")

    print()
    linea(f"Por que {mejor['fecha']} saca {mejor['puntaje']}:")
    for concepto, resta in mejor["detalle"]:
        linea(f"  {concepto:<44} {resta:+d}" if resta else f"  {concepto:<44}  0")
    linea(f"  {'=' * 44} {'=' * 4}")
    linea(f"  {'total':<44} {mejor['puntaje']:+d}")
    return mejor


def delta(ingenua: dict, mejor: dict, actividad: str, dias: list[dict]) -> None:
    titulo("QUE CAMBIO")
    ev = rubrica.evaluar(ingenua, actividad)
    evitar = sum(1 for d in dias if rubrica.evaluar(d, actividad)["puntaje"] < 5)
    equipo, indice = plan(mejor, dias)

    if ingenua["time"] == mejor["fecha"]:
        linea(f"Ambos eligen {mejor['fecha']}: la skill no cambia el dia, cambia lo que se afirma de el.")
        linea("  A: 'ese dia llueve poco'  (sin puntaje, sin equipo, sin horizonte)")
        linea(f"  B: {mejor['puntaje']}/10 {mejor['veredicto']}, {equipo}, "
              f"confianza {rubrica.confianza(indice)} (dia {indice} del pronostico)")
        linea(f"  B ademas descarta {evitar} de {len(dias)} dias como Evitar; A los presenta todos como opciones.")
    else:
        linea(f"A eligio {ingenua['time']} (seco y caluroso) -> {ev['puntaje']}/10 {ev['veredicto']}")
        linea(f"B elige  {mejor['fecha']} -> {mejor['puntaje']}/10 {mejor['veredicto']}")
        linea(f"Ganancia: {mejor['puntaje'] - ev['puntaje']:+d} puntos, y la decision cambia de {ev['veredicto']} "
              f"a {mejor['veredicto']}.")
        linea(f"Motivo del cambio: la skill penaliza lo que A no mira "
              f"({', '.join(c for c, r in ev['detalle'] if r)})")
        linea(f"Y B descarta {evitar} de {len(dias)} dias como Evitar.")
    linea("La skill no cambia los datos: cambia el criterio, el orden y las salvaguardas.")


def _ajuste_actividad(detalle: list[tuple[str, int]]) -> int:
    """Suma solo las restas propias de la actividad (las 3 primeras son generales)."""
    return sum(r for c, r in detalle[3:] if not c.startswith(("tope", "suelo")))


def contraste_actividades(dias: list[dict]) -> None:
    titulo("MISMA PREVISION, DISTINTA ACTIVIDAD")
    ancla = max((rubrica.evaluar(d, "ciclismo") for d in dias), key=lambda e: e["puntaje"])
    linea(f"El dia {ancla['fecha']}, que es el mejor para ciclismo, visto por cada actividad:")
    print(f"\n  {'Actividad':<12}{'Puntaje':<10}{'Ajuste':<9}{'Veredicto':<12}Por que")
    print("  " + "-" * 12 + "-" * 10 + "-" * 9 + "-" * 12 + "-" * 24)
    for actividad in ("ciclismo", "playa", "caminata", "picnic"):
        e = rubrica.evaluar(ancla["datos"], actividad)
        ajuste = _ajuste_actividad(e["detalle"])
        punt, ajuste_txt = f"{e['puntaje']}/10", f"{ajuste:+d}" if ajuste else "0"
        print(f"  {actividad:<12}{punt:<10}{ajuste_txt:<9}{e['veredicto']:<12}{e['motivo']}")

    print()
    linea("Y el mejor dia de cada actividad en toda la semana:")
    for actividad in ("ciclismo", "playa", "caminata", "picnic"):
        mejor = max((rubrica.evaluar(d, actividad) for d in dias), key=lambda e: e["puntaje"])
        punt = f"{mejor['puntaje']}/10"
        print(f"    {actividad:<10}{mejor['fecha']:<12}{punt:<10}{mejor['veredicto']}")
    linea("Un host sin la skill no sabe que 'mejor' depende de la actividad.")


async def comparar_ciudades(cliente: Client, ciudades: list[str], actividad: str, dias: int) -> None:
    titulo(f"REGLA DE LA SKILL: comparar ciudades con la misma actividad ({actividad})")
    filas = []
    for ciudad in ciudades:
        datos = await traer(cliente, ciudad, dias)
        evals = [rubrica.evaluar(d, actividad) for d in datos["dias"]]
        mejor = max(evals, key=lambda e: e["puntaje"])
        aceptables = sum(1 for e in evals if e["puntaje"] >= 5)
        filas.append((datos["ubicacion"].split(",")[0], mejor, aceptables, sum(e["puntaje"] for e in evals) / len(evals)))
        linea(f"{datos['ubicacion']}: {len(evals)} dias consultados")
    filas.sort(key=lambda f: (-f[1]["puntaje"], -f[2], -f[3]))
    print(f"\n  {'Ciudad':<20}{'Mejor dia':<12}{'Puntaje':<10}{'Veredicto':<12}{'Dias >=5':<10}Media")
    print("  " + "-" * 20 + "-" * 12 + "-" * 10 + "-" * 12 + "-" * 10 + "-" * 6)
    for nombre, mejor, aceptables, media in filas:
        punt = f"{mejor['puntaje']}/10"
        print(f"  {nombre[:19]:<20}{mejor['fecha']:<12}{punt:<10}{mejor['veredicto']:<12}{aceptables:<10}{media:.1f}")
    linea("La skill fija la actividad y pide una llamada por ciudad; el orden lo decide el host.")


def _proveedor(args) -> object:
    """Proveedor real, o guionizado para el humo sin red."""
    if args.guionizado:
        leer = {"server": "Clima", "uri": "skill://clima/SKILL.md"}
        criterios = {"server": "Clima", "uri": "skill://actividad-al-aire-libre/references/criterios.md"}
        return ProveedorGuionizado([
            Respuesta(None, [Llamada("c1", "read_skill", leer)]),
            Respuesta("(guion) primera respuesta; el modelo real diria algo util aqui."),
            Respuesta(None, [Llamada("c2", "read_skill", leer)]),
            Respuesta("(guion) segunda respuesta, con el contexto anterior."),
            Respuesta(None, [Llamada("c3", "read_resource", criterios)]),
            Respuesta("(guion) tercera respuesta, tras leer la rubrica."),
        ])
    return crear_proveedor(args.proveedor)


def resumen_paso(evento: dict) -> str:
    """Empareja cada llamada con su resultado: 'read_skill(2218 B), pronostico(error)'."""
    pares = []
    for nombre, resultado in zip(evento["llamadas"], evento["resultados"]):
        estado = "error" if resultado["error"] else f"{resultado['bytes']} B"
        pares.append(f"{nombre}({estado})")
    return ", ".join(pares) or "respuesta final"


async def con_llm(cliente: Client, pregunta: str, dias: list[dict], actividad: str, args) -> None:
    """Las dos ramas del modelo sobre la misma pregunta, comparadas con el oraculo."""
    for con_skill, etiqueta in ((False, "C) LLM SIN SKILL"), (True, "D) LLM CON SKILL")):
        titulo(f"{etiqueta} ({args.proveedor if not args.guionizado else 'guionizado'})")
        try:
            proveedor = _proveedor(args)
        except ProveedorError as e:
            linea(f"proveedor no disponible: {e}")
            linea("usa --guionizado para el humo sin red")
            return
        host = HostLLM(cliente, proveedor, max_pasos=args.pasos, presupuesto_tokens=args.tokens, zona=args.zona)
        resultado = await host.responder(pregunta, con_skill=con_skill)
        for evento in resultado.eventos:
            linea(f"paso {evento['paso']}: {resumen_paso(evento)}")
        linea(f"tokens: {resultado.tokens}")
        print(f"\n{resultado.texto}\n")

    mejor = max((rubrica.evaluar(d, actividad) for d in dias), key=lambda e: e["puntaje"])
    titulo("ORACULO DETERMINISTA (referencia)")
    linea(f"mejor dia: {mejor['fecha']} ({mejor['puntaje']}/10, {mejor['veredicto']}) para {actividad}")


async def chat_interactivo(cliente: Client, args) -> None:
    """Espera consultas del usuario y conserva el contexto entre turnos."""
    try:
        proveedor = _proveedor(args)
    except ProveedorError as e:
        linea(f"proveedor no disponible: {e}")
        linea("usa --guionizado para probar el chat sin red")
        return

    host = HostLLM(cliente, proveedor, max_pasos=args.pasos, presupuesto_tokens=args.tokens, zona=args.zona)
    historial: list[dict] = []  # el mismo historial en cada turno conserva el contexto
    titulo("CHAT: escribe tu consulta")
    linea("comandos: /limpiar borra el contexto, /salir termina")

    while True:
        try:
            texto = (await asyncio.to_thread(input, "\nTú> ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not texto:
            continue
        if texto.lower() in ("/salir", "salir", "exit", "quit"):
            break
        if texto.lower() == "/limpiar":
            historial.clear()
            linea("(contexto borrado)")
            continue

        resultado = await host.responder(texto, con_skill=not args.sin_skill, historial=historial)
        for evento in resultado.eventos:
            linea(f"  paso {evento['paso']}: {resumen_paso(evento)}")
        turnos = sum(m["role"] == "user" for m in historial)
        linea(f"  tokens: {resultado.tokens} | turno {turnos} | contexto: {len(historial)} mensajes")
        print(f"\n{resultado.texto}\n")


async def main() -> None:
    ap = argparse.ArgumentParser(description="Caso real: con skill vs sin skill")
    ap.add_argument("--ciudad", default="Pereira")
    ap.add_argument("--actividad", default="ciclismo", choices=rubrica.ACTIVIDADES + ("otra",))
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--sin-red", action="store_true", help="usa una prevision de ejemplo")
    ap.add_argument("--ciudades", default="", help="ej. 'Pereira,Medellin,Cartagena'")
    ap.add_argument("--comparar", action="store_true",
                    help="modo A/B determinista con pregunta fija (por defecto: chat interactivo)")
    ap.add_argument("--llm", action="store_true", help="con --comparar, anade las ramas del modelo")
    ap.add_argument("--sin-skill", action="store_true", help="en el chat, no expone skills")
    ap.add_argument("--proveedor", default="deepseek", choices=["deepseek", "openai", "ollama"])
    ap.add_argument("--guionizado", action="store_true", help="modelo simulado, sin red ni clave")
    ap.add_argument("--pasos", type=int, default=int(os.environ.get("HOST_MAX_PASOS") or 6))
    ap.add_argument("--tokens", type=int, default=int(os.environ.get("HOST_TOKENS") or 12_000))
    ap.add_argument("--zona", default=os.environ.get("HOST_ZONA"))
    args = ap.parse_args()
    cargar_env()
    actividad = "caminata" if args.actividad == "otra" else args.actividad

    if not args.comparar:
        async with Client(server.mcp) as cliente:
            await chat_interactivo(cliente, args)
        return

    titulo("CASO REAL")
    horizonte = len(EJEMPLO["dias"]) if args.sin_red else args.dias
    linea(f'Pregunta: "¿Que dia me conviene para {actividad} en {args.ciudad} estos {horizonte} dias?"')
    linea(f"Datos: {'ejemplo fijo (sin red)' if args.sin_red else 'Open-Meteo en vivo'}")

    async with Client(server.mcp) as cliente:
        if args.sin_red:
            datos = EJEMPLO
        else:
            datos = await traer(cliente, args.ciudad, args.dias)
        dias = datos["dias"]

        titulo("DATOS (una sola llamada, la misma para A y B)")
        linea(f"ubicacion: {datos['ubicacion']}")
        linea(f"{len(dias)} dias, unidades {datos['unidades']['temperature_2m_max']} / "
              f"{datos['unidades']['precipitation_sum']} / {datos['unidades']['wind_speed_10m_max']}")

        titulo("A) HOST SIN SKILL")
        ingenua = sin_skill(dias, datos["unidades"], actividad)

        titulo("B) HOST CON SKILL (la lee por MCP)")
        mejor = await con_skill(cliente, dias, actividad)

        delta(ingenua, mejor, actividad, dias)
        contraste_actividades(dias)

        if args.ciudades:
            ciudades = [c.strip() for c in args.ciudades.split(",") if c.strip()]
            await comparar_ciudades(cliente, ciudades, actividad, args.dias)

        if args.llm:
            pregunta = f"¿Que dia me conviene para {actividad} en {args.ciudad}?"
            await con_llm(cliente, pregunta, dias, actividad, args)

    titulo("Fin")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, OSError, ValueError):
            pass
    asyncio.run(main())
