"""Pruebas del proyecto, sin red ni claves: servidor, skills por MCP, rubrica, host y proveedores.

Ejecutar: pip install pytest  y luego  pytest -v
"""

import hashlib
import random
from pathlib import Path
from typing import Any, Literal

import httpx
import mcp_types as t
import pytest
from mcp import Client, MCPError
from pydantic import TypeAdapter

import proveedor
import rubrica
import server
from host import HostLLM, HostSkills, SkillNoVerificada
from mcp_skills import SkillsExtension
from proveedor import (
    Llamada,
    ProveedorError,
    ProveedorGuionizado,
    ProveedorOllama,
    ProveedorOpenAI,
    Respuesta,
)

LUGAR = {"name": "Pereira", "admin1": "Risaralda", "country": "Colombia", "latitude": 4.81,
         "longitude": -75.69, "timezone": "America/Bogota", "population": 477027, "id": 1}
ACTUAL = {"current_units": {"temperature_2m": "°C"},
          "current": {"time": "2026-12-02T10:00", "temperature_2m": 22.4, "weather_code": 2}}
DIARIO = {"daily_units": {"temperature_2m_max": "°C"},
          "daily": {"time": ["2026-12-02", "2026-12-03"], "weather_code": [61, 95],
                    "temperature_2m_max": [26.0, 25.1]}}
Raw = TypeAdapter(dict[str, Any])


class GetParams(t.RequestParams):
    uri: str


class GetRequest(t.Request[GetParams, Literal["skills/get"]]):
    method: Literal["skills/get"] = "skills/get"
    params: GetParams


class ListRequest(t.Request[t.RequestParams, Literal["skills/list"]]):
    method: Literal["skills/list"] = "skills/list"
    params: t.RequestParams = t.RequestParams()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def red(monkeypatch):
    """Simula Open-Meteo y registra las peticiones recibidas."""
    peticiones = []

    def handler(req: httpx.Request) -> httpx.Response:
        peticiones.append(req)
        if req.url.params.get("name") == "falla":
            return httpx.Response(500)
        if "geocoding" in req.url.host:
            return httpx.Response(200, json={"results": [LUGAR]} if req.url.params["name"] == "Pereira" else {})
        return httpx.Response(200, json=ACTUAL if "current" in req.url.params else DIARIO)

    real = httpx.AsyncClient
    monkeypatch.setattr(server.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return peticiones


# --- Servidor -------------------------------------------------------------------------------------

@pytest.mark.anyio
async def test_herramientas_registradas():
    async with Client(server.mcp) as c:
        assert {x.name for x in (await c.list_tools()).tools} == {"buscar_ubicacion", "clima_actual", "pronostico_diario"}


@pytest.mark.anyio
async def test_clima_actual(red):
    async with Client(server.mcp) as c:
        r = await c.call_tool("clima_actual", {"ciudad": "Pereira"})
    assert not r.is_error
    assert r.structured_content["ubicacion"] == "Pereira, Risaralda, Colombia"
    assert r.structured_content["condicion"] == "Parcialmente nublado"
    assert r.structured_content["unidades"]["temperature_2m"] == "°C"
    assert "countryCode" not in red[0].url.params  # parámetros None no se envían
    assert "temperature_unit" not in red[1].url.params  # métrico = valores por defecto


@pytest.mark.anyio
async def test_imperial_y_pais(red):
    async with Client(server.mcp) as c:
        await c.call_tool("clima_actual", {"ciudad": "Pereira", "codigo_pais": "co", "unidades": "imperial"})
    assert red[0].url.params["countryCode"] == "CO"
    assert red[1].url.params["temperature_unit"] == "fahrenheit"


@pytest.mark.anyio
async def test_pronostico(red):
    async with Client(server.mcp) as c:
        r = await c.call_tool("pronostico_diario", {"ciudad": "Pereira", "dias": 2})
    dias = r.structured_content["dias"]
    assert [d["condicion"] for d in dias] == ["Lluvia ligera", "Tormenta eléctrica"]
    assert dias[0]["time"] == "2026-12-02" and dias[1]["temperature_2m_max"] == 25.1
    assert red[1].url.params["forecast_days"] == "2"


@pytest.mark.anyio
async def test_buscar_ubicacion_recorta_campos(red):
    async with Client(server.mcp) as c:
        r = await c.call_tool("buscar_ubicacion", {"nombre": "Pereira"})
    assert not r.is_error and "id" not in str(r.structured_content)


@pytest.mark.anyio
async def test_errores_legibles_para_el_modelo(red):
    async with Client(server.mcp) as c:
        inexistente = await c.call_tool("clima_actual", {"ciudad": "Zzzz"})
        http_500 = await c.call_tool("buscar_ubicacion", {"nombre": "falla"})
        fuera_de_rango = await c.call_tool("pronostico_diario", {"ciudad": "Pereira", "dias": 99})
    assert inexistente.is_error and "No encontré" in inexistente.content[0].text
    assert http_500.is_error and "HTTPStatusError" in http_500.content[0].text
    assert fuera_de_rango.is_error


# --- Skills por MCP -------------------------------------------------------------------------------

@pytest.mark.anyio
async def test_extension_declarada_y_catalogo():
    async with Client(server.mcp) as c:
        assert "io.modelcontextprotocol/skills" in c.server_capabilities.extensions
        r = await c.session.send_request(ListRequest(), Raw)
        assert r["resultType"] == "complete" and "ttlMs" in r and "cacheScope" in r
        assert {s["frontmatter"]["name"] for s in r["skills"]} == {
            "clima", "actividad-al-aire-libre", "riego-agricola", "ventana-construccion"
        }


@pytest.mark.anyio
async def test_get_y_error_para_uri_desconocida():
    async with Client(server.mcp) as c:
        g = await c.session.send_request(GetRequest(params=GetParams(uri="skill://clima/SKILL.md")), Raw)
        assert g["skill"]["uri"] == "skill://clima/SKILL.md"
        with pytest.raises(MCPError) as e:
            await c.session.send_request(GetRequest(params=GetParams(uri="skill://nope/SKILL.md")), Raw)
        assert e.value.code == -32602


@pytest.mark.anyio
async def test_contenido_coincide_con_el_manifiesto_de_todas_las_skills():
    async with Client(server.mcp) as c:
        skills = (await c.session.send_request(ListRequest(), Raw))["skills"]
        assert "skill://actividad-al-aire-libre/references/criterios.md" in {m["uri"] for s in skills for m in s["resources"]}
        for s in skills:
            for m in s["resources"]:
                servido = (await c.read_resource(m["uri"])).contents[0].text.encode("utf-8")
                assert "sha256:" + hashlib.sha256(servido).hexdigest() == m["digest"] and len(servido) == m["size"]


def test_manifiesto_con_crlf_binarios_y_yaml_completo(tmp_path: Path):
    carpeta = tmp_path / "demo"
    carpeta.mkdir()
    texto = b"---\r\nname: demo\r\ndescription: >\r\n  Skill de\r\n  prueba\r\nallowed-tools: [Bash, Read]\r\n---\r\n# Demo\r\n"
    binario = b"\xff\xfe\x00binario"
    (carpeta / "SKILL.md").write_bytes(texto)  # CRLF, como lo guardaria un editor de Windows
    (carpeta / "datos.bin").write_bytes(binario)
    ext = SkillsExtension(tmp_path)
    entrada = ext._entradas["skill://demo/SKILL.md"]
    assert entrada["frontmatter"] == {"name": "demo", "description": "Skill de prueba\n", "allowed-tools": ["Bash", "Read"]}
    assert {m["uri"]: m["digest"] for m in entrada["resources"]} == {
        "skill://demo/SKILL.md": "sha256:" + hashlib.sha256(texto).hexdigest(),
        "skill://demo/datos.bin": "sha256:" + hashlib.sha256(binario).hexdigest(),
    }
    recursos = {str(r.uri): r for r in ext._recursos}
    assert recursos["skill://demo/SKILL.md"].text.encode() == texto  # lo servido == lo hasheado
    assert recursos["skill://demo/datos.bin"].data == binario  # el binario se sirve como blob


# --- Rubrica --------------------------------------------------------------------------------------

def _dia(**cambios):
    base = {"time": "2026-12-03", "weather_code": 1, "temperature_2m_max": 25, "temperature_2m_min": 17,
            "precipitation_sum": 0.0, "precipitation_probability_max": 0, "wind_speed_10m_max": 10}
    return base | cambios


def test_rubrica_el_detalle_siempre_suma_el_puntaje():
    azar = random.Random(1)
    for _ in range(300):
        d = _dia(weather_code=azar.choice([0, 3, 61, 82, 95]), precipitation_sum=azar.uniform(0, 30),
                 precipitation_probability_max=azar.uniform(0, 100), wind_speed_10m_max=azar.uniform(0, 70),
                 temperature_2m_max=azar.uniform(15, 38), temperature_2m_min=azar.uniform(0, 22))
        for actividad in rubrica.ACTIVIDADES:
            e = rubrica.evaluar(d, actividad)
            assert 10 + sum(r for _, r in e["detalle"]) == e["puntaje"] and 0 <= e["puntaje"] <= 10


@pytest.mark.parametrize("campo, valor, resta", [
    ("precipitation_probability_max", 19.9, 0), ("precipitation_probability_max", 20, -1),
    ("precipitation_sum", 15, -2), ("precipitation_sum", 15.01, -3),
    ("wind_speed_10m_max", 29.9, -1), ("wind_speed_10m_max", 30, -2),
])
def test_rubrica_fronteras_de_criterios_md(campo, valor, resta):
    e = rubrica.evaluar(_dia(**{campo: valor}), "otra")
    assert e["detalle"][{"precipitation_probability_max": 0, "precipitation_sum": 1, "wind_speed_10m_max": 2}[campo]][1] == resta


def test_rubrica_la_tormenta_pone_techo_y_los_veredictos():
    e = rubrica.evaluar(_dia(weather_code=95), "playa")  # el resto del dia es perfecto
    assert e["puntaje"] == 2 and e["motivo"] == "tormenta electrica" and e["veredicto"] == "Evitar"
    assert [rubrica.veredicto(p) for p in (8, 7, 5, 4)] == ["Ideal", "Aceptable", "Aceptable", "Evitar"]


# --- Host: skills verificadas y bucle del agente -----------------------------------------------------

class Corrompe:
    """Proxy del cliente que altera la lectura de recursos: solo la primera vez, o siempre."""

    def __init__(self, cliente, siempre):
        self._c, self._siempre, self._n = cliente, siempre, 0

    def __getattr__(self, nombre):
        return getattr(self._c, nombre)

    async def read_resource(self, uri):
        r = await self._c.read_resource(uri)
        self._n += 1
        if self._siempre or self._n == 1:
            r.contents[0].text += " "
        return r


@pytest.mark.anyio
async def test_host_detecta_manipulacion_y_se_recupera_de_un_manifiesto_viejo():
    async with Client(server.mcp) as c:
        assert (await HostSkills(Corrompe(c, False), "Clima").leer_skill("skill://clima/SKILL.md"))["contenido"]
        with pytest.raises(SkillNoVerificada, match="no coincide"):
            await HostSkills(Corrompe(c, True), "Clima").leer_skill("skill://clima/SKILL.md")


@pytest.mark.anyio
async def test_host_solo_lee_archivos_del_manifiesto():
    async with Client(server.mcp) as c:
        h = HostSkills(c, "Clima")
        for uri in ("skill://nope/x.md", "skill://clima/../x.md"):
            with pytest.raises(SkillNoVerificada):
                await h.leer_recurso(uri)
        assert "no confiable" in h.texto_para_modelo(await h.leer_skill("skill://clima/SKILL.md"))


@pytest.mark.anyio
async def test_bucle_cachea_repetidas_y_sobrevive_a_errores(red):
    llamar = lambda i, **a: Llamada(i, "clima_actual", a)
    guion = ProveedorGuionizado([
        Respuesta(None, [llamar("1", ciudad="Pereira"), llamar("2", ciudad="Pereira"), llamar("3", ciudad="Zzzz")]),
        Respuesta("listo"),
    ])
    async with Client(server.mcp) as c:
        r = await HostLLM(c, guion).responder("¿clima?")
    resultados = r.eventos[0]["resultados"]
    assert [x["repetida"] for x in resultados] == [False, True, False]
    assert [x["error"] for x in resultados] == [False, False, True]
    assert (r.texto, r.pasos) == ("listo", 2)


@pytest.mark.anyio
async def test_bucle_respeta_presupuesto_de_tokens_y_de_pasos(red):
    gasto = Respuesta(None, [Llamada("1", "clima_actual", {"ciudad": "Pereira"})], 9000)
    infinito = [Respuesta(None, [Llamada(f"c{i}", "clima_actual", {"ciudad": f"Ciudad{i}"})]) for i in range(8)]
    async with Client(server.mcp) as c:
        tokens = await HostLLM(c, ProveedorGuionizado([gasto, gasto])).responder("x")
        pasos = await HostLLM(c, ProveedorGuionizado(infinito)).responder("x")
    assert tokens.texto.startswith("Presupuesto de tokens agotado")
    assert pasos.texto.startswith("No convergi") and pasos.pasos == 6


@pytest.mark.anyio
async def test_bucle_bloquea_skills_de_otro_servidor_y_conserva_el_historial():
    ajena = Llamada("1", "read_skill", {"server": "Otro", "uri": "skill://clima/SKILL.md"})
    guion = ProveedorGuionizado([Respuesta(None, [ajena]), Respuesta("fin"), Respuesta("segundo turno")])
    historial: list[dict] = []
    async with Client(server.mcp) as c:
        host = HostLLM(c, guion)
        await host.responder("uno", historial=historial)
        await host.responder("dos", historial=historial)
    assert any("no a 'Otro'" in m.get("contenido", "") for m in historial)
    assert [m["content"] for m in historial if m["role"] == "user"] == ["uno", "dos"]


@pytest.mark.anyio
async def test_host_indice_muestra_el_servidor_de_cada_skill():
    async with Client(server.mcp) as c:
        indice = await HostSkills(c, "Clima").indice()
    assert "servidor: Clima" in indice
    assert "skill://clima/SKILL.md" in indice


@pytest.mark.anyio
async def test_host_acepta_el_origen_sin_distinguir_mayusculas():
    llamada = Llamada("1", "read_skill", {"server": " clima ", "uri": "skill://clima/SKILL.md"})
    guion = ProveedorGuionizado([Respuesta(None, [llamada]), Respuesta("ok")])
    async with Client(server.mcp) as c:
        resultado = await HostLLM(c, guion).responder("x")
    assert resultado.eventos[0]["resultados"][0]["error"] is False


@pytest.mark.anyio
async def test_contexto_incluye_fecha_y_zona(monkeypatch):
    monkeypatch.setattr("host._ahora", lambda zona: ("2026-12-02 22:00", "-05"))
    guion = ProveedorGuionizado([Respuesta("ok")])
    async with Client(server.mcp) as c:
        await HostLLM(c, guion).responder("¿y el sabado?")
    sistema = guion.vistos[0][0]["content"]
    assert "2026-12-02 22:00 (-05)" in sistema
    assert sistema.index("## Ahora") > sistema.index("## Skills disponibles")  # prefijo estable primero


# --- Proveedores ----------------------------------------------------------------------------------

MENSAJES = [
    {"role": "system", "content": "sistema"}, {"role": "user", "content": "hola"},
    {"role": "assistant", "content": "", "llamadas": [{"id": "t1", "nombre": "clima_actual", "argumentos": {"ciudad": "Pereira"}}]},
    {"role": "tool", "id": "t1", "nombre": "clima_actual", "contenido": "{}", "error": False},
]
HERRAMIENTAS = [{"name": "clima_actual", "description": "d", "input_schema": {"type": "object"}}]


def _cliente(cuerpo, vistas):
    def handler(req):
        vistas.append(req)
        return httpx.Response(200, json=cuerpo)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.anyio
async def test_proveedor_openai_compatible_y_ollama_mapean_llamadas():
    vistas = []
    cuerpo = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "t9", "type": "function", "function": {"name": "clima_actual", "arguments": '{"ciudad": "Cali"}'}}]}}],
        "usage": {"total_tokens": 7}}
    oai = ProveedorOpenAI("m", "k", "https://x/v1/", cliente=_cliente(cuerpo, vistas), nombre="deepseek")
    r = await oai.responder(MENSAJES, HERRAMIENTAS)
    assert str(vistas[0].url) == "https://x/v1/chat/completions" and vistas[0].headers["authorization"] == "Bearer k"
    assert (oai.nombre, r.tokens, r.llamadas) == ("deepseek", 7, [Llamada("t9", "clima_actual", {"ciudad": "Cali"})])

    cuerpo = {"message": {"content": "", "tool_calls": [{"function": {"name": "clima_actual", "arguments": {"ciudad": "Cali"}}}]},
              "prompt_eval_count": 10, "eval_count": 5}
    r = await ProveedorOllama("q", cliente=_cliente(cuerpo, vistas)).responder(MENSAJES, HERRAMIENTAS)
    assert str(vistas[1].url) == "http://127.0.0.1:11434/api/chat"
    assert (r.tokens, r.llamadas) == (15, [Llamada("call_0", "clima_actual", {"ciudad": "Cali"})])


def test_crear_proveedor_usa_el_registro_y_explica_lo_que_falta(monkeypatch):
    monkeypatch.setattr(proveedor, "cargar_env", lambda *a, **k: None)  # un .env real no debe alterar la prueba
    for variable in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    for nombre, clave in (("deepseek", "DEEPSEEK_API_KEY"), ("openai", "OPENAI_API_KEY")):
        with pytest.raises(ProveedorError, match=clave):
            proveedor.crear_proveedor(nombre)
        monkeypatch.setenv(clave, "k")
        assert proveedor.crear_proveedor(nombre).nombre == nombre
    assert proveedor.crear_proveedor("ollama").nombre == "ollama"
    with pytest.raises(ProveedorError, match="desconocido"):
        proveedor.crear_proveedor("otro")
# --- Riego agrícola -------------------------------------------------------------------------------

from rubrica import evaluar_riego


def _dia_riego(**cambios):
    base = {
        "time": "2026-06-15",
        "temperature_2m_max": 28.0,
        "temperature_2m_min": 16.0,
        "precipitation_sum": 0.0,
        "precipitation_probability_max": 10,
        "wind_speed_10m_max": 15,
        "relative_humidity_2m_mean": 65,
    }
    return base | cambios


def test_rubrica_riego_maiz_sin_lluvia_rega():
    """Maíz, ET₀ ~4.5, Kc 1.2 → ETc ~5.4, sin lluvia → riega 5.4 mm (umbral 3.0)."""
    dia = _dia_riego(temperature_2m_max=30, temperature_2m_min=18, precipitation_sum=0, precipitation_probability_max=0)
    r = evaluar_riego(dia, cultivo="maiz", lat=4.8)
    assert r.regar is True
    assert r.lamina_mm == round(r.necesidad_neta, 1)
    assert r.umbral == 3.0
    assert r.kc_usado == 1.2
    assert r.cultivo_usado == "maiz"
    # Auditoría: suma de detalle ≈ necesidad neta
    suma = sum(v for _, v in r.detalle)
    assert abs(suma - r.necesidad_neta) < 0.1


def test_rubrica_riego_con_lluvia_efectiva_no_rega():
    """Lluvia 8 mm con prob 60% → Pe=8, ETc~5.4 → necesidad -2.6 → NO riega."""
    dia = _dia_riego(temperature_2m_max=28, temperature_2m_min=16, precipitation_sum=8, precipitation_probability_max=60)
    r = evaluar_riego(dia, cultivo="maiz", lat=4.8)
    assert r.regar is False
    assert r.lamina_mm == 0
    assert r.pe == 8.0
    assert "≤ umbral" in r.motivo


def test_rubrica_riego_lluvia_poca_no_cuenta():
    """Lluvia 1 mm prob 20% → Pe=0 (prob<30 y mm<2)."""
    dia = _dia_riego(precipitation_sum=1, precipitation_probability_max=20)
    r = evaluar_riego(dia, cultivo="maiz", lat=4.8)
    assert r.pe == 0.0
    assert "Pe 0.0 mm" in r.motivo


def test_rubrica_riego_cultivo_desconocido_us_defecto():
    """Cultivo no tabulado → usa genérico (umbral 2.5, Kc 1.0)."""
    dia = _dia_riego()
    r = evaluar_riego(dia, cultivo="zanahoria")
    assert r.umbral == 2.5
    assert r.kc_usado == 1.0
    assert "genérico" in r.cultivo_usado


def test_rubrica_riego_etapa_cambia_kc():
    """Etapa 'ini' en maíz usa Kc 0.3, no 1.2."""
    dia = _dia_riego()
    r_ini = evaluar_riego(dia, cultivo="maiz", etapa="ini")
    r_med = evaluar_riego(dia, cultivo="maiz", etapa="med")
    assert r_ini.kc_usado == 0.3
    assert r_med.kc_usado == 1.2
    assert r_ini.et0_ajustada == r_med.et0_ajustada  # ET₀ igual, cambia Kc
    assert r_ini.necesidad_neta < r_med.necesidad_neta


def test_rubrica_riego_ajuste_viento_y_hr():
    """Viento >30 → +10% ET₀; HR <60 → +10% ET₀."""
    dia = _dia_riego(wind_speed_10m_max=35, relative_humidity_2m_mean=50)
    r = evaluar_riego(dia, cultivo="maiz", lat=4.8)
    # ET₀ base ~4.5, viento +10% → ~4.95, HR +10% → ~5.45
    assert r.et0_ajustada > r.et0 * 1.19  # compuesto ~1.21


def test_rubrica_riego_momento_calor():
    """T_max ≥30 → mañana."""
    dia = _dia_riego(temperature_2m_max=32)
    r = evaluar_riego(dia, cultivo="maiz")
    assert "mañana" in r.momento
    assert "antes 10h" in r.momento  # T_max ≥30 → evitar evaporación


def test_rubrica_riego_confianza():
    assert rubrica.confianza(1) == "alta"
    assert rubrica.confianza(3) == "alta"
    assert rubrica.confianza(4) == "media"
    assert rubrica.confianza(7) == "media"
    assert rubrica.confianza(8) == "baja"
    assert rubrica.confianza(10) == "baja"
# --- Ventana construcción ---------------------------------------------------------------------------

from rubrica import evaluar_construccion, mejor_dia_construccion


def _dia_construccion(**cambios):
    base = {
        "time": "2026-06-15",
        "temperature_2m_max": 24.0,
        "temperature_2m_min": 14.0,
        "precipitation_sum": 0.0,
        "precipitation_probability_max": 10,
        "wind_speed_10m_max": 15,
        "relative_humidity_2m_mean": 60,
        "weather_code": 0,
    }
    return base | cambios


def test_rubrica_construccion_general_viable():
    """Día perfecto → VIABLE riesgo bajo."""
    dia = _dia_construccion()
    r = evaluar_construccion(dia, "general")
    assert r.viable is True
    assert r.riesgo == "bajo"
    assert r.etiqueta == "VIABLE · riesgo bajo"
    assert r.motivo == "todos los criterios cumplidos"


def test_rubrica_construccion_general_no_viable_por_tormenta():
    """Weather code 95 (tormenta) → NO VIABLE general."""
    dia = _dia_construccion(weather_code=95)
    r = evaluar_construccion(dia, "general")
    assert r.viable is False
    assert r.etiqueta == "NO VIABLE"
    assert "tormenta" in r.motivo.lower() or "95" in r.motivo


def test_rubrica_construccion_hormigon_temp_alta_duro():
    """Hormigón: T_max 32°C >30 → NO VIABLE (duro)."""
    dia = _dia_construccion(temperature_2m_max=32)
    r = evaluar_construccion(dia, "hormigon")
    assert r.viable is False
    assert "hormigon: temp_max >30" in r.duros_fallados


def test_rubrica_construccion_hormigon_hr_baja_duro():
    """Hormigón: HR 35% <40 → NO VIABLE (duro)."""
    dia = _dia_construccion(relative_humidity_2m_mean=35)
    r = evaluar_construccion(dia, "hormigon")
    assert r.viable is False
    assert "hormigon: hr <40" in r.duros_fallados


def test_rubrica_construccion_hormigon_avisos_riesgo_medio():
    """Hormigón: T_max 28°C (aviso), viento 25 km/h (aviso) → VIABLE riesgo medio."""
    dia = _dia_construccion(temperature_2m_max=28, wind_speed_10m_max=25)
    r = evaluar_construccion(dia, "hormigon")
    assert r.viable is True
    assert r.riesgo == "medio"
    assert len(r.avisos_fallados) == 2


def test_rubrica_construccion_pintura_hr_alta_duro():
    """Pintura: HR 85% >80 → NO VIABLE (duro)."""
    dia = _dia_construccion(relative_humidity_2m_mean=85)
    r = evaluar_construccion(dia, "pintura")
    assert r.viable is False
    assert "pintura: hr >80" in r.duros_fallados


def test_rubrica_construccion_techumbre_viento_duro():
    """Techumbre: viento 45 km/h ≥40 → NO VIABLE (duro)."""
    dia = _dia_construccion(wind_speed_10m_max=45)
    r = evaluar_construccion(dia, "techumbre")
    assert r.viable is False
    assert "techumbre: viento >=40" in r.duros_fallados


def test_rubrica_construccion_excavacion_lluvia_acumulada_duro():
    """Excavación: lluvia día 8 + anterior 5 = 13 ≥10 → NO VIABLE (duro)."""
    dia = _dia_construccion(precipitation_sum=8)
    r = evaluar_construccion(dia, "excavacion", lluv_mm_ant=5.0)
    assert r.viable is False
    assert "excavacion: lluv_mm_dia_ant >=10" in r.duros_fallados


def test_rubrica_construccion_albanileria_multiples_duros():
    """Albañilería: T_max 32 + viento 35 → NO VIABLE (múltiples duros)."""
    dia = _dia_construccion(temperature_2m_max=32, wind_speed_10m_max=35)
    r = evaluar_construccion(dia, "albanileria")
    assert r.viable is False
    assert len(r.duros_fallados) >= 2


def test_rubrica_construccion_gruas_viento_extremo_duro():
    """Grúas: viento 50 km/h ≥45 → NO VIABLE (duro)."""
    dia = _dia_construccion(wind_speed_10m_max=50)
    r = evaluar_construccion(dia, "gruas")
    assert r.viable is False
    assert "gruas: viento >=45" in r.duros_fallados


def test_rubrica_construccion_mejor_dia_selecciona_viable_riesgo_bajo():
    """Entre días VIABLE, elige el de riesgo más bajo."""
    dias = [
        _dia_construccion(temperature_2m_max=28, wind_speed_10m_max=25),  # hormigón: 2 avisos = medio
        _dia_construccion(),  # perfecto = bajo
        _dia_construccion(relative_humidity_2m_mean=82),  # hormigón: HR<40 no, pero HR>80 aviso general = medio
    ]
    idx, resultados = mejor_dia_construccion(dias, "hormigon")
    assert idx == 1  # el día perfecto
    assert resultados[1].riesgo == "bajo"


def test_rubrica_construccion_mejor_dia_todos_no_viable_menos_malo():
    """Si todos NO VIABLE, elige el que menos duros falla."""
    dias = [
        _dia_construccion(temperature_2m_max=36),  # general duro: temp>35
        _dia_construccion(weather_code=95),  # general duro: tormenta
        _dia_construccion(wind_speed_10m_max=55),  # general duro: viento>50
    ]
    idx, resultados = mejor_dia_construccion(dias, "hormigon")
    # día 1 (tormenta) solo falla 1 duro general; los otros suman el duro de hormigón
    assert idx == 1
    assert all(not r.viable for r in resultados)
    assert len(resultados[1].duros_fallados) == 1


def test_rubrica_construccion_confianza():
    assert rubrica.confianza(1) == "alta"
    assert rubrica.confianza(3) == "alta"
    assert rubrica.confianza(4) == "media"
    assert rubrica.confianza(7) == "media"
    assert rubrica.confianza(8) == "baja"
    assert rubrica.confianza(10) == "baja"


def test_rubrica_construccion_faena_desconocida_usa_general():
    """Faena no tabulada → usa criterios generales."""
    dia = _dia_construccion(temperature_2m_max=36)  # general duro
    r = evaluar_construccion(dia, "faena_inexistente")
    assert r.faena == "general"
    assert r.viable is False
