"""Proveedores de LLM detras de una interfaz minima.

Sin SDKs: cada proveedor es un POST JSON con httpx, para que se pueda verificar
el mapeo con `httpx.MockTransport` sin red ni claves. Los mensajes usan un
formato neutro propio:

    {"role": "system"|"user", "content": str}
    {"role": "assistant", "content": str, "llamadas": [{"id", "nombre", "argumentos"}]}
    {"role": "tool", "id": str, "nombre": str, "contenido": str, "error": bool}
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx


class ProveedorError(RuntimeError):
    """El proveedor no pudo responder o devolvio algo inesperado."""


@dataclass(frozen=True)
class Llamada:
    id: str
    nombre: str
    argumentos: dict[str, Any]


@dataclass
class Respuesta:
    texto: str | None
    llamadas: list[Llamada] = field(default_factory=list)
    tokens: int = 0


class Proveedor(Protocol):
    nombre: str

    async def responder(self, mensajes: list[dict], herramientas: list[dict]) -> Respuesta: ...


class ProveedorGuionizado:
    """Devuelve respuestas en orden y guarda lo que vio. Solo para pruebas y humo, sin red."""

    nombre = "guionizado"

    def __init__(self, respuestas: list[Respuesta]):
        self._respuestas = list(respuestas)
        self.vistos: list[list[dict]] = []
        self.herramientas: list[dict] = []

    async def responder(self, mensajes: list[dict], herramientas: list[dict]) -> Respuesta:
        self.vistos.append([dict(m) for m in mensajes])
        self.herramientas = herramientas
        return self._respuestas.pop(0) if self._respuestas else Respuesta(texto="(guion agotado)")


def _herramientas_function(herramientas: list[dict]) -> list[dict]:
    return [
        {"type": "function",
         "function": {"name": h["name"], "description": h.get("description", ""), "parameters": h["input_schema"]}}
        for h in herramientas
    ]


def _mensajes_openai(mensajes: list[dict]) -> list[dict]:
    salida: list[dict] = []
    for m in mensajes:
        if m["role"] == "assistant" and m.get("llamadas"):
            salida.append({
                "role": "assistant",
                "content": m.get("content") or None,
                "tool_calls": [
                    {"id": l["id"], "type": "function",
                     "function": {"name": l["nombre"], "arguments": json.dumps(l["argumentos"], ensure_ascii=False)}}
                    for l in m["llamadas"]
                ],
            })
        elif m["role"] == "tool":
            salida.append({"role": "tool", "tool_call_id": m["id"], "content": m["contenido"]})
        else:
            salida.append({"role": m["role"], "content": m["content"]})
    return salida


class _ProveedorHTTP:
    def __init__(self, nombre: str, modelo: str, url: str, cabeceras: dict[str, str], temperatura: float = 0.0,
                 timeout: float = 60.0, cliente: httpx.AsyncClient | None = None):
        self.nombre = nombre
        self._modelo = modelo
        self._url = url
        self._cabeceras = cabeceras
        self._temperatura = temperatura
        self._timeout = timeout
        self._cliente = cliente

    async def _post(self, payload: dict) -> dict:
        try:
            if self._cliente is not None:
                r = await self._cliente.post(self._url, json=payload, headers=self._cabeceras)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as cliente:
                    r = await cliente.post(self._url, json=payload, headers=self._cabeceras)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:
            raise ProveedorError(f"{self._url}: {e.__class__.__name__}") from e
        except ValueError as e:
            raise ProveedorError(f"{self._url}: respuesta no JSON") from e


class ProveedorOpenAI(_ProveedorHTTP):
    """API compatible con OpenAI (POST /chat/completions): OpenAI, DeepSeek y similares."""

    def __init__(self, modelo: str, api_key: str, base: str = "https://api.openai.com/v1",
                 temperatura: float = 0.0, cliente: httpx.AsyncClient | None = None, nombre: str = "openai"):
        super().__init__(nombre, modelo, f"{base.rstrip('/')}/chat/completions",
                         {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                         temperatura, cliente=cliente)

    async def responder(self, mensajes: list[dict], herramientas: list[dict]) -> Respuesta:
        payload: dict[str, Any] = {
            "model": self._modelo,
            "messages": _mensajes_openai(mensajes),
            "temperature": self._temperatura,
        }
        if herramientas:
            payload["tools"] = _herramientas_function(herramientas)
        datos = await self._post(payload)
        mensaje = datos["choices"][0]["message"]
        llamadas = [
            Llamada(id=tc["id"], nombre=tc["function"]["name"],
                    argumentos=json.loads(tc["function"].get("arguments") or "{}"))
            for tc in mensaje.get("tool_calls") or []
        ]
        return Respuesta(texto=mensaje.get("content") or None, llamadas=llamadas,
                         tokens=(datos.get("usage") or {}).get("total_tokens", 0))


class ProveedorOllama(_ProveedorHTTP):
    """Ollama local: POST /api/chat con stream=false."""

    def __init__(self, modelo: str, host: str = "http://127.0.0.1:11434",
                 temperatura: float = 0.0, cliente: httpx.AsyncClient | None = None):
        super().__init__("ollama", modelo, f"{host.rstrip('/')}/api/chat", {"Content-Type": "application/json"},
                         temperatura, cliente=cliente)

    async def responder(self, mensajes: list[dict], herramientas: list[dict]) -> Respuesta:
        neutros = []
        for m in mensajes:
            if m["role"] == "assistant" and m.get("llamadas"):
                neutros.append({"role": "assistant", "content": m.get("content") or "",
                                "tool_calls": [{"function": {"name": l["nombre"], "arguments": l["argumentos"]}}
                                               for l in m["llamadas"]]})
            elif m["role"] == "tool":
                neutros.append({"role": "tool", "content": m["contenido"], "tool_name": m["nombre"]})
            else:
                neutros.append({"role": m["role"], "content": m["content"]})

        payload: dict[str, Any] = {"model": self._modelo, "messages": neutros, "stream": False,
                                   "options": {"temperature": self._temperatura}}
        if herramientas:
            payload["tools"] = _herramientas_function(herramientas)
        mensaje = (datos := await self._post(payload))["message"]
        llamadas = []
        for i, tc in enumerate(mensaje.get("tool_calls") or []):
            funcion = tc["function"]
            argumentos = funcion.get("arguments")
            if isinstance(argumentos, str):
                argumentos = json.loads(argumentos or "{}")
            llamadas.append(Llamada(id=f"call_{i}", nombre=funcion["name"], argumentos=argumentos or {}))
        tokens = int(datos.get("prompt_eval_count", 0)) + int(datos.get("eval_count", 0))
        return Respuesta(texto=mensaje.get("content") or None, llamadas=llamadas, tokens=tokens)


def cargar_env(ruta: Path | None = None) -> None:
    """Carga KEY=VALUE desde .env sin pisar variables ya definidas: el entorno manda."""
    archivo = ruta or Path(__file__).with_name(".env")
    if not archivo.exists():
        return
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.removeprefix("export ").partition("=")
        clave, valor = clave.strip(), valor.strip().strip('"').strip("'")
        if clave and valor:
            os.environ.setdefault(clave, valor)


# Proveedores con API compatible con OpenAI: nombre -> (prefijo de variables, modelo, base, ayuda si falta la clave)
COMPATIBLES = {
    "deepseek": ("DEEPSEEK", "deepseek-flash", "https://api.deepseek.com", "copia .env.example a .env y pon tu clave"),
    "openai": ("OPENAI", "gpt-4o-mini", "https://api.openai.com/v1", "entorno o .env"),
}


def crear_proveedor(nombre: str = "deepseek") -> Proveedor:
    """Construye el proveedor pedido: variables del entorno, con .env como respaldo."""
    cargar_env()
    if nombre in COMPATIBLES:
        prefijo, modelo, base, ayuda = COMPATIBLES[nombre]
        if not (clave := os.environ.get(f"{prefijo}_API_KEY")):
            raise ProveedorError(f"falta {prefijo}_API_KEY ({ayuda})")
        return ProveedorOpenAI(os.environ.get(f"{prefijo}_MODEL") or modelo, clave,
                               os.environ.get(f"{prefijo}_BASE_URL") or base, nombre=nombre)
    if nombre == "ollama":
        return ProveedorOllama(os.environ.get("OLLAMA_MODEL") or "llama3.1",
                               os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434")
    raise ProveedorError(f"proveedor desconocido: {nombre} (usa deepseek, openai u ollama)")
