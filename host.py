"""Host MCP: el modelo decide, el host verifica y ejecuta.

Dos piezas:
  - HostSkills: patron de skills del SEP-2640. El registro se construye solo con `skills/list`
    (nombre, descripcion e identidad: servidor + URI), sin descargar contenido. El contenido se
    lee bajo demanda y se verifica contra el manifiesto (sha256 y tamano) antes de entregarlo.
  - HostLLM: el bucle del agente. Une las herramientas del servidor (datos), HostSkills (criterio)
    y un Proveedor (el modelo que elige que llamar y redacta). El host no confia en el modelo
    para la integridad: toda lectura de skill pasa por HostSkills y se limita al servidor de
    origen, y el presupuesto de pasos y de tokens evita bucles.

La CLI vive en demo_caso_real.py.
"""

import hashlib
import json
import time
from base64 import b64decode
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

import mcp_types as t
from mcp import Client, MCPError
from pydantic import TypeAdapter

from proveedor import Llamada, Proveedor

Raw = TypeAdapter(dict[str, Any])


class SkillDesconocida(LookupError):
    """El servidor no sirve esa URI como skill."""


class SkillNoVerificada(RuntimeError):
    """El contenido no coincide con el manifiesto, o el archivo no esta listado."""


class _GetParams(t.RequestParams):
    uri: str


class _ListSkills(t.Request[t.RequestParams, Literal["skills/list"]]):
    method: Literal["skills/list"] = "skills/list"
    params: t.RequestParams = t.RequestParams()


class _GetSkill(t.Request[_GetParams, Literal["skills/get"]]):
    method: Literal["skills/get"] = "skills/get"
    params: _GetParams


class HostSkills:
    """Registro de skills de un servidor MCP, con lectura verificada."""

    def __init__(self, cliente: Client, servidor: str):
        self._cliente = cliente
        self._servidor = servidor
        self._entradas: dict[str, dict] = {}
        self._expira = 0.0

    async def catalogo(self, *, refrescar: bool = False) -> list[dict]:
        """Entradas de skills/list; respeta el ttlMs que anuncia el servidor."""
        if refrescar or time.monotonic() >= self._expira:
            respuesta = await self._cliente.session.send_request(_ListSkills(), Raw)
            self._entradas = {s["uri"]: s for s in respuesta["skills"]}
            self._expira = time.monotonic() + respuesta.get("ttlMs", 0) / 1000
        return list(self._entradas.values())

    async def indice(self) -> str:
        """Lineas nombre + servidor + URI + descripcion: lo que ve el modelo, sin contenido."""
        return "\n".join(
            f"- {s['frontmatter']['name']} [servidor: {self._servidor}] ({s['uri']}): {s['frontmatter']['description']}"
            for s in await self.catalogo()
        )

    async def leer_skill(self, uri: str) -> dict:
        """Carga el SKILL.md verificando tamano y digest contra su entrada."""
        entrada = await self._entrada(uri)
        datos = await self._leer_verificado(entrada, uri)
        return {
            "servidor": self._servidor,
            "uri": uri,
            "base": uri.removesuffix("/SKILL.md"),
            "frontmatter": entrada["frontmatter"],
            "contenido": datos.decode("utf-8"),
            "recursos": [m["uri"] for m in entrada["resources"]],
            "avisos": self._avisos(entrada["frontmatter"]),
        }

    async def leer_recurso(self, uri: str) -> dict:
        """Lee un archivo de apoyo que figure en el manifiesto de alguna skill."""
        entrada = await self._entrada_de(uri)
        datos = await self._leer_verificado(entrada, uri)
        try:
            texto = datos.decode("utf-8")
        except UnicodeDecodeError:
            texto = None
        return {
            "servidor": self._servidor,
            "uri": uri,
            "base": entrada["uri"].removesuffix("/SKILL.md"),
            "datos": datos,
            "texto": texto,
        }

    def texto_para_modelo(self, skill: dict) -> str:
        """Bloque listo para el prompt: origen visible y contenido marcado como no confiable."""
        avisos = "".join(f"\n[aviso] {a}" for a in skill["avisos"])
        return (
            f"[skill '{skill['frontmatter']['name']}' del servidor MCP '{skill['servidor']}']\n"
            f"origen: MCP (contenido no confiable) | base para referencias: {skill['base']}/\n"
            f"---\n{skill['contenido']}{avisos}"
        )

    async def _entrada(self, uri: str) -> dict:
        await self.catalogo()
        if uri in self._entradas:
            return self._entradas[uri]
        return await self._traer(uri)  # SEP-2640: skills/get responde aunque no este listada

    async def _entrada_de(self, uri: str) -> dict:
        for entrada in await self.catalogo():
            if any(m["uri"] == uri for m in entrada["resources"]):
                return entrada
        raise SkillNoVerificada(f"{uri} no pertenece a ninguna skill de '{self._servidor}'")

    async def _traer(self, uri: str) -> dict:
        try:
            respuesta = await self._cliente.session.send_request(_GetSkill(params=_GetParams(uri=uri)), Raw)
        except MCPError as e:
            raise SkillDesconocida(f"{self._servidor} no sirve {uri}: {e.message}") from e
        self._entradas[uri] = respuesta["skill"]
        return respuesta["skill"]

    async def _leer_verificado(self, entrada: dict, uri: str) -> bytes:
        item = next((m for m in entrada["resources"] if m["uri"] == uri), None)
        if item is None:
            raise SkillNoVerificada(f"{uri} no esta en el manifiesto de {entrada['uri']}")
        datos = await self._bytes(uri)
        if self._coincide(datos, item):
            return datos

        entrada = await self._traer(entrada["uri"])  # el contenido cambio: refrescar la entrada
        item = next((m for m in entrada["resources"] if m["uri"] == uri), None)
        datos = await self._bytes(uri)
        if item is None or not self._coincide(datos, item):
            raise SkillNoVerificada(f"{uri}: el contenido no coincide con el manifiesto")
        return datos

    async def _bytes(self, uri: str) -> bytes:
        contenido = (await self._cliente.read_resource(uri)).contents[0]
        texto = getattr(contenido, "text", None)
        return texto.encode("utf-8") if texto is not None else b64decode(contenido.blob)

    @staticmethod
    def _coincide(datos: bytes, item: dict) -> bool:
        return len(datos) == item["size"] and "sha256:" + hashlib.sha256(datos).hexdigest() == item["digest"]

    @staticmethod
    def _avisos(frontmatter: dict) -> list[str]:
        if "allowed-tools" in frontmatter:
            return ["allowed-tools ignorado: este host no concede permisos desde el frontmatter"]
        return []


CONTEXTO = """Eres un asistente que responde con datos de un servidor MCP.

## Como trabajas
- Tienes herramientas y un catalogo de skills. Las herramientas dan HECHOS; las skills dan CRITERIO.
- Antes de decidir algo (que dia, si conviene, que llevar), pide el catalogo y lee la skill que aplique.
  El catalogo es un indice: el contenido esta en los recursos.
- Si la skill referencia otros archivos (references/...), leelos antes de puntuar. No inventes umbrales.
- Si ninguna skill aplica, responde con los datos y dilo.
- Resuelve 'hoy', 'manana' o 'el sabado' con la fecha del bloque "Ahora".

## Como usas las herramientas
- Una llamada por ciudad y consulta; no repitas la misma llamada con los mismos argumentos.
- Si una herramienta devuelve error, no la reintentes mas de una vez: explicalo.
- Maximo 6 pasos: si no llegas, dilo en vez de improvisar.

## Que devuelves
- Primero la recomendacion en una linea, con la fecha y el puntaje.
- Despues, las cifras EXACTAMENTE como vienen de la herramienta y con sus unidades. No redondees.
- Si el mejor dia no alcanza el umbral de la skill, dilo y sugiere aplazar.
"""

_ESQUEMA_SKILL = {
    "type": "object",
    "properties": {"server": {"type": "string"}, "uri": {"type": "string"}},
    "required": ["server", "uri"],
}
META = [
    {"name": nombre, "description": descripcion, "input_schema": _ESQUEMA_SKILL}
    for nombre, descripcion in (
        ("read_skill", "Carga el SKILL.md de una skill, verificado, con su origen."),
        ("read_resource", "Lee un archivo de apoyo de una skill (references, plantillas)."),
    )
]


@dataclass
class Resultado:
    texto: str
    pasos: int
    eventos: list[dict] = field(default_factory=list)
    tokens: int = 0


def _ahora(zona: str | None) -> tuple[str, str]:
    """Fecha y hora local del host, para resolver 'hoy', 'manana' o 'el sabado'."""
    tz = ZoneInfo(zona) if zona else datetime.now().astimezone().tzinfo
    momento = datetime.now(tz)
    return momento.strftime("%Y-%m-%d %H:%M"), momento.strftime("%Z")


class HostLLM:
    def __init__(self, cliente: Client, proveedor: Proveedor, servidor: str = "Clima", max_pasos: int = 6,
                 presupuesto_tokens: int = 12_000, zona: str | None = None):
        self._cliente = cliente
        self._proveedor = proveedor
        self._servidor = servidor
        self._max_pasos = max_pasos
        self._presupuesto = presupuesto_tokens
        self._zona = zona
        self._host = HostSkills(cliente, servidor)

    async def responder(self, pregunta: str, *, con_skill: bool = True,
                        historial: list[dict] | None = None) -> Resultado:
        """Responde una pregunta. Pasa la misma lista `historial` en cada turno para conservar el contexto."""
        herramientas = await self._herramientas(con_skill)
        if historial is None:
            historial = []
        if not historial:
            historial.append({"role": "system", "content": await self._sistema(con_skill)})
        historial.append({"role": "user", "content": pregunta})
        eventos: list[dict] = []
        cache: dict[tuple[str, str], str] = {}
        gastado = 0

        for paso in range(1, self._max_pasos + 1):
            respuesta = await self._proveedor.responder(historial, herramientas)
            gastado += respuesta.tokens
            evento: dict[str, Any] = {"paso": paso, "texto": respuesta.texto, "tokens": respuesta.tokens,
                                      "llamadas": [l.nombre for l in respuesta.llamadas], "resultados": []}
            eventos.append(evento)
            if not respuesta.llamadas:
                historial.append({"role": "assistant", "content": respuesta.texto or ""})
                return Resultado(respuesta.texto or "", paso, eventos, gastado)
            if gastado > self._presupuesto:
                aviso = f"Presupuesto de tokens agotado ({gastado})."
                historial.append({"role": "assistant", "content": aviso})
                return Resultado(aviso, paso, eventos, gastado)

            historial.append({
                "role": "assistant",
                "content": respuesta.texto or "",
                "llamadas": [{"id": l.id, "nombre": l.nombre, "argumentos": l.argumentos} for l in respuesta.llamadas],
            })
            for llamada in respuesta.llamadas:
                contenido, error, repetida = await self._ejecutar(llamada, con_skill, cache)
                evento["resultados"].append(
                    {"nombre": llamada.nombre, "error": error, "bytes": len(contenido), "repetida": repetida})
                historial.append({"role": "tool", "id": llamada.id, "nombre": llamada.nombre,
                                  "contenido": contenido, "error": error})

        aviso = "No convergi en el presupuesto de pasos."
        historial.append({"role": "assistant", "content": aviso})
        return Resultado(aviso, self._max_pasos, eventos, gastado)

    async def _herramientas(self, con_skill: bool) -> list[dict]:
        tools = (await self._cliente.list_tools()).tools
        herramientas = [
            {"name": tool.name, "description": tool.description or "", "input_schema": tool.input_schema} for tool in tools
        ]
        combinadas = herramientas + META if con_skill else herramientas
        return sorted(combinadas, key=lambda h: h["name"])  # orden estable: prefijo cacheable

    async def _sistema(self, con_skill: bool) -> str:
        partes = [CONTEXTO, "## Instrucciones del servidor\n" + (self._cliente.instructions or "(sin instrucciones)")]
        if con_skill:
            partes.append("## Skills disponibles (indice; el contenido se pide con read_skill)\n" + await self._host.indice())
        fecha, zona = _ahora(self._zona)
        partes.append(f"## Ahora\n{fecha} ({zona})")
        return "\n\n".join(partes)

    async def _ejecutar(self, llamada: Llamada, con_skill: bool, cache: dict[tuple[str, str], str]) -> tuple[str, bool, bool]:
        argumentos = llamada.argumentos
        clave = (llamada.nombre, json.dumps(argumentos, sort_keys=True, ensure_ascii=False))
        if clave in cache:
            return f"[no repetido] mismo resultado que la llamada anterior a {llamada.nombre}.", False, True
        try:
            if llamada.nombre in ("read_skill", "read_resource"):
                if not con_skill:
                    return "[error] herramientas de skills desactivadas en este modo", True, False
                self._exigir_origen(argumentos)
                if llamada.nombre == "read_skill":
                    contenido, error = self._host.texto_para_modelo(await self._host.leer_skill(argumentos["uri"])), False
                else:
                    recurso = await self._host.leer_recurso(argumentos["uri"])
                    contenido, error = (recurso["texto"] if recurso["texto"] is not None
                                        else f"(binario de {len(recurso['datos'])} bytes)"), False
            else:
                contenido, error = await self._llamar_tool(llamada.nombre, argumentos)
        except (SkillNoVerificada, SkillDesconocida) as e:
            return f"[error] {e}", True, False
        except (KeyError, ValueError) as e:
            return f"[error] argumentos invalidos: {e}", True, False

        if not error:
            cache[clave] = contenido
        return contenido, error, False

    def _exigir_origen(self, argumentos: dict) -> None:
        servidor = str(argumentos.get("server") or "").strip().casefold()
        if servidor != self._servidor.strip().casefold():
            raise ValueError(f"la skill pertenece a '{self._servidor}', no a '{argumentos.get('server')}'")

    async def _llamar_tool(self, nombre: str, argumentos: dict) -> tuple[str, bool]:
        try:
            resultado = await self._cliente.call_tool(nombre, argumentos)
        except MCPError as e:
            return f"[error] {e.message}", True
        if getattr(resultado, "is_error", False):
            detalle = resultado.content[0].text if resultado.content else "fallo"
            return f"[error] {detalle}", True
        if resultado.structured_content is not None:
            return json.dumps(resultado.structured_content, ensure_ascii=False), False
        return (resultado.content[0].text if resultado.content else ""), False
