"""Skills over MCP (SEP-2640) para el SDK de Python v2.

Cada subcarpeta de `raiz` con un SKILL.md se publica como skill:
  - `frontmatter` es el YAML completo, tal como lo escribio el autor
  - cada archivo del directorio es un recurso skill://<nombre>/<ruta>
  - `skills/list` y `skills/get` devuelven el manifiesto completo de archivos
    (sha256 y tamano de cada uno, SKILL.md incluido)
"""

import hashlib
import mimetypes
import re
from pathlib import Path
from typing import Any

import yaml
from mcp import MCPError
from mcp.server.mcpserver import Extension, MethodBinding, ResourceBinding
from mcp.server.mcpserver.resources import BinaryResource, Resource, TextResource
from mcp_types import INVALID_PARAMS, RequestParams

CACHE = {"resultType": "complete", "ttlMs": 300_000, "cacheScope": "public"}
NOMBRE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
MARCADORES = (".md", ".markdown")


class _GetParams(RequestParams):
    uri: str


def _frontmatter(texto: str) -> dict[str, Any]:
    """Devuelve el frontmatter YAML completo, sin recortar campos (SEP-2640)."""
    bloque = FRONTMATTER.match(texto.lstrip("\ufeff"))
    if bloque is None:
        raise ValueError("SKILL.md debe empezar con frontmatter YAML delimitado por ---")
    datos = yaml.safe_load(bloque.group(1))
    if not isinstance(datos, dict):
        raise ValueError("el frontmatter YAML debe ser un objeto")  # noqa: TRY004 - documento mal formado, no un argumento
    return datos


def _recurso(uri: str, archivo: Path, datos: bytes, nombre: str, descripcion: str | None) -> Resource:
    """Recurso con el mimeType del archivo, binario si sus bytes no son UTF-8."""
    mime = "text/markdown" if archivo.suffix.lower() in MARCADORES else (mimetypes.guess_type(archivo.name)[0] or "")
    extra = {"description": descripcion} if descripcion else {}
    try:
        return TextResource(uri=uri, name=nombre, mime_type=mime or "text/plain", text=datos.decode("utf-8"), **extra)
    except UnicodeDecodeError:
        return BinaryResource(uri=uri, name=nombre, mime_type=mime or "application/octet-stream", data=datos, **extra)


class SkillsExtension(Extension):
    identifier = "io.modelcontextprotocol/skills"

    def __init__(self, raiz: Path):
        self._entradas: dict[str, dict[str, Any]] = {}
        self._recursos: list[Resource] = []
        for skill_md in sorted(raiz.glob("*/SKILL.md")):
            carpeta = skill_md.parent
            fm = _frontmatter(skill_md.read_text(encoding="utf-8"))
            nombre, descripcion = fm.get("name"), fm.get("description")

            if not isinstance(nombre, str) or nombre != carpeta.name or not NOMBRE.fullmatch(nombre):
                raise ValueError(f"{skill_md}: 'name' debe ser '{carpeta.name}' (minusculas, numeros y guiones)")
            if not isinstance(descripcion, str) or not 0 < len(descripcion) <= 1024:
                raise ValueError(f"{skill_md}: 'description' debe ser texto de 1 a 1024 caracteres")

            manifiesto = []
            for archivo in sorted(p for p in carpeta.rglob("*") if p.is_file()):
                datos = archivo.read_bytes()  # el digest cubre exactamente los bytes servidos
                uri = f"skill://{carpeta.name}/{archivo.relative_to(carpeta).as_posix()}"
                manifiesto.append(
                    {"uri": uri, "digest": "sha256:" + hashlib.sha256(datos).hexdigest(), "size": len(datos)}
                )
                es_skill_md = archivo == skill_md
                self._recursos.append(
                    _recurso(
                        uri,
                        archivo,
                        datos,
                        nombre=nombre if es_skill_md else archivo.name,
                        descripcion=descripcion if es_skill_md else None,
                    )
                )

            uri_skill = f"skill://{carpeta.name}/SKILL.md"
            self._entradas[uri_skill] = {"uri": uri_skill, "frontmatter": fm, "resources": manifiesto}

    def resources(self):
        return [ResourceBinding(r) for r in self._recursos]

    def methods(self):
        return (
            MethodBinding("skills/list", RequestParams, self._listar),
            MethodBinding("skills/get", _GetParams, self._obtener),
        )

    async def _listar(self, ctx, params):
        return {"skills": list(self._entradas.values()), **CACHE}

    async def _obtener(self, ctx, params):
        if params.uri not in self._entradas:
            raise MCPError(INVALID_PARAMS, f"Skill desconocida: {params.uri}")
        return {"skill": self._entradas[params.uri], **CACHE}
