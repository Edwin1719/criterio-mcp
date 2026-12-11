"""Servidor MCP de clima con Open-Meteo (gratis, sin API key).

Requiere: pip install "mcp[cli]>=2,<3" httpx
Archivos: server.py, mcp_skills.py y la carpeta skills/ deben estar juntos
Probar:   npx @modelcontextprotocol/inspector python server.py
"""

from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_skills import SkillsExtension

GEO = "https://geocoding-api.open-meteo.com/v1/search"
METEO = "https://api.open-meteo.com/v1/forecast"
IMPERIAL = {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch"}
CAMPOS = ("name", "admin1", "country", "latitude", "longitude", "timezone", "population")
WMO = {
    0: "Despejado", 1: "Mayormente despejado", 2: "Parcialmente nublado", 3: "Nublado",
    45: "Niebla", 48: "Niebla con escarcha",
    51: "Llovizna ligera", 53: "Llovizna moderada", 55: "Llovizna intensa",
    56: "Llovizna helada ligera", 57: "Llovizna helada intensa",
    61: "Lluvia ligera", 63: "Lluvia moderada", 65: "Lluvia fuerte",
    66: "Lluvia helada ligera", 67: "Lluvia helada fuerte",
    71: "Nevada ligera", 73: "Nevada moderada", 75: "Nevada fuerte", 77: "Granos de nieve",
    80: "Chubascos ligeros", 81: "Chubascos moderados", 82: "Chubascos violentos",
    85: "Chubascos de nieve ligeros", 86: "Chubascos de nieve fuertes",
    95: "Tormenta eléctrica", 96: "Tormenta con granizo ligero", 99: "Tormenta con granizo fuerte",
}

Pais = Annotated[str | None, Field(description="Código ISO de 2 letras para evitar ambigüedad, ej. 'CO'")]
Unidades = Literal["metrico", "imperial"]  # metrico: °C, km/h, mm. imperial: °F, mph, pulgadas

mcp = MCPServer(
    "Clima",
    version="0.1.0",
    instructions="Clima actual y pronóstico de cualquier ciudad (Open-Meteo). Usa clima_actual o "
    "pronostico_diario directamente con el nombre; buscar_ubicacion solo si el nombre es ambiguo. "
    "Guía de uso y presentación: skill://clima/SKILL.md",
    extensions=[SkillsExtension(Path(__file__).parent / "skills")],
)
LECTURA = ToolAnnotations(read_only_hint=True, open_world_hint=True)


async def _get(url: str, **params: Any) -> dict:
    """GET que omite parámetros None. En el SDK v2 solo ToolError llega al modelo con su mensaje."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, params={k: v for k, v in params.items() if v is not None})
            r.raise_for_status()
            return r.json()
    except httpx.HTTPError as e:
        raise ToolError(f"Error consultando Open-Meteo ({e.__class__.__name__}). Intenta de nuevo.") from e


async def _lugares(nombre: str, cantidad: int, pais: str | None) -> list[dict]:
    data = await _get(GEO, name=nombre, count=cantidad, language="es", countryCode=pais and pais.upper())
    return [{k: r.get(k) for k in CAMPOS} for r in data.get("results", [])]


async def _meteo(ciudad: str, pais: str | None, unidades: str, **params: Any) -> dict:
    """Geocodifica la ciudad y consulta el pronóstico; añade 'ubicacion' a la respuesta."""
    lugares = await _lugares(ciudad, 1, pais)
    if not lugares:
        raise ToolError(f"No encontré '{ciudad}'. Prueba otra ortografía o indica codigo_pais.")
    lugar = lugares[0]
    data = await _get(
        METEO, latitude=lugar["latitude"], longitude=lugar["longitude"], timezone="auto",
        **(IMPERIAL if unidades == "imperial" else {}), **params,
    )
    data["ubicacion"] = ", ".join(filter(None, (lugar["name"], lugar["admin1"], lugar["country"])))
    return data


@mcp.tool(annotations=LECTURA)
async def buscar_ubicacion(
    nombre: str, cantidad: Annotated[int, Field(ge=1, le=10)] = 5, codigo_pais: Pais = None
) -> list[dict]:
    """Busca ciudades por nombre y devuelve coordenadas. Útil para resolver nombres ambiguos."""
    return await _lugares(nombre, cantidad, codigo_pais)


@mcp.tool(annotations=LECTURA)
async def clima_actual(ciudad: str, codigo_pais: Pais = None, unidades: Unidades = "metrico") -> dict[str, Any]:
    """Clima actual de una ciudad: temperatura, sensación térmica, humedad, precipitación y viento."""
    d = await _meteo(
        ciudad, codigo_pais, unidades,
        current="temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,"
        "weather_code,wind_speed_10m,wind_direction_10m,is_day",
    )
    c = d["current"]
    return {"ubicacion": d["ubicacion"], **c, "condicion": WMO.get(c["weather_code"]), "unidades": d["current_units"]}


@mcp.tool(annotations=LECTURA)
async def pronostico_diario(
    ciudad: str, dias: Annotated[int, Field(ge=1, le=16)] = 5, codigo_pais: Pais = None, unidades: Unidades = "metrico"
) -> dict[str, Any]:
    """Pronóstico día por día: condición, temperaturas, precipitación, probabilidad de lluvia y viento."""
    d = await _meteo(
        ciudad, codigo_pais, unidades, forecast_days=dias,
        daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
        "precipitation_probability_max,wind_speed_10m_max",
    )
    filas = [dict(zip(d["daily"], fila)) for fila in zip(*d["daily"].values())]  # columnas -> una fila por día
    for f in filas:
        f["condicion"] = WMO.get(f["weather_code"])
    return {"ubicacion": d["ubicacion"], "dias": filas, "unidades": d["daily_units"]}


if __name__ == "__main__":
    mcp.run()
