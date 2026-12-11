"""Prueba de transporte: arranca server.py como proceso hijo y habla JSON-RPC por stdio.

El resto de la suite usa `Client(server.mcp)` en memoria, que no ejercita el arranque
del proceso ni el transporte real. Esta prueba cubre ese hueco en una sola sesion:
capacidades, herramientas, skills verificadas por el cable y validacion de argumentos.
Arrancar un proceso por prueba costaria ~3 s cada vez, por eso va todo en una.
"""

import os
import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from host import HostSkills

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _servidor() -> StdioServerParameters:
    """El mismo interprete que corre pytest, con el entorno heredado."""
    return StdioServerParameters(command=sys.executable, args=[str(RAIZ / "server.py")], env=dict(os.environ))


@pytest.mark.anyio
async def test_stdio_extremo_a_extremo():
    async with Client(_servidor()) as c:
        # 1. El proceso arranca, se identifica y declara la extension de skills.
        assert c.server_info is not None and c.server_info.name == "Clima"
        assert "io.modelcontextprotocol/skills" in (c.server_capabilities.extensions or {})

        # 2. Expone las tres herramientas.
        assert {t.name for t in (await c.list_tools()).tools} == {
            "buscar_ubicacion",
            "clima_actual",
            "pronostico_diario",
        }

        # 3. Sirve cada archivo de cada skill como recurso.
        uris = {str(r.uri) for r in (await c.list_resources()).resources}
        assert "skill://clima/SKILL.md" in uris
        assert "skill://actividad-al-aire-libre/references/criterios.md" in uris

        # 4. El host recorre el cable: skills/list, resources/read y verificacion sha256.
        skill = await HostSkills(c, "Clima").leer_skill("skill://clima/SKILL.md")
        assert skill["frontmatter"]["name"] == "clima"
        assert skill["contenido"].startswith("---")

        # 5. Un argumento fuera de rango vuelve como error legible, no como traza.
        fuera_de_rango = await c.call_tool("pronostico_diario", {"ciudad": "Pereira", "dias": 99})
        assert fuera_de_rango.is_error
