"""Implementacion determinista de las rubricas de las skills.

Una sola rubrica por skill, y todas en este modulo, para que el resultado sea auditable y
reproducible:

- Actividad al aire libre: `evaluar()` devuelve puntaje, veredicto y detalle; siempre
  10 + suma(restas) == puntaje (salvo techo).
- Riego agricola: `evaluar_riego()` devuelve decision, lamina y detalle (ET0 - lluvia efectiva).
- Ventana de construccion: `evaluar_construccion()` y `mejor_dia_construccion()` devuelven
  viabilidad, riesgo y medidas por faena.

Asume unidades metricas (C, km/h, mm, %), como indican los criterios.md. Si la consulta fue
imperial, convierte antes de llamar.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# ══════════════════════════════════════════════════════════════════════════════
# 1. Actividad al aire libre (skills/actividad-al-aire-libre)
# ══════════════════════════════════════════════════════════════════════════════

ACTIVIDADES = ("caminata", "senderismo", "ciclismo", "running", "picnic", "evento", "playa", "piscina")
TORMENTA = (95, 96, 99)
MUY_MALO = (82, 56, 57, 66, 67, 75, 86)


def _lluvia_prob(p: float) -> int:
    return 0 if p < 20 else -1 if p < 40 else -2 if p < 60 else -3 if p < 80 else -4


def _lluvia_mm(mm: float) -> int:
    return 0 if mm < 1 else -1 if mm < 5 else -2 if mm <= 15 else -3


def _viento(v: float) -> int:
    return 0 if v < 20 else -1 if v < 30 else -2 if v < 40 else -3 if v < 50 else -5


def _ajustes_actividad(actividad: str, d: dict) -> list[tuple[str, int]]:
    mx, mn = d["temperature_2m_max"], d["temperature_2m_min"]
    v, p, mm = d["wind_speed_10m_max"], d["precipitation_probability_max"], d["precipitation_sum"]
    if actividad in ("caminata", "senderismo"):
        return [
            (f"caminata: max {mx:.0f} C", -2 if mx >= 30 else 0),
            (f"caminata: min {mn:.0f} C", -1 if mn < 5 else 0),
            (f"caminata: lluvia {mm:.1f} mm (resbaladizo)", -1 if mm >= 5 else 0),
        ]
    if actividad in ("ciclismo", "running"):
        return [
            (f"{actividad}: max {mx:.0f} C", -3 if mx >= 30 else -1 if mx >= 27 else 0),
            (f"{actividad}: viento {v:.0f} km/h", -1 if v >= 30 else 0),
        ]
    if actividad in ("picnic", "evento"):
        return [
            (f"picnic: lluvia {p:.0f} %", -2 if p >= 40 else 0),
            (f"picnic: viento {v:.0f} km/h", -2 if v >= 25 else 0),
        ]
    if actividad in ("playa", "piscina"):
        return [(f"playa: max {mx:.0f} C", -3 if mx < 24 else -1 if mx < 27 else 0)]
    return []


def evaluar(dia: dict, actividad: str = "caminata") -> dict:
    """Puntua un dia del pronostico. Devuelve puntaje, veredicto, motivo y detalle."""
    v, p, mm = dia["wind_speed_10m_max"], dia["precipitation_probability_max"], dia["precipitation_sum"]
    codigo = dia["weather_code"]

    detalle = [
        (f"lluvia {p:.0f} %", _lluvia_prob(p)),
        (f"precipitacion {mm:.1f} mm", _lluvia_mm(mm)),
        (f"viento {v:.0f} km/h", _viento(v)),
        *_ajustes_actividad(actividad, dia),
    ]
    bruto = 10 + sum(resta for _, resta in detalle)

    tope, techo = 10, ""
    if codigo in TORMENTA:
        tope, techo = 2, "tormenta electrica"
    elif codigo in MUY_MALO:
        tope, techo = 3, "chubascos violentos o lluvia helada"
    if v >= 60:
        tope, techo = min(tope, 3), techo or "viento >= 60 km/h"

    penalizaciones = [(c, r) for c, r in detalle if r < 0]
    puntaje = max(0, min(bruto, tope))
    if puntaje != bruto:
        detalle.append((f"tope {tope} ({techo})" if bruto > puntaje else "suelo 0", puntaje - bruto))

    if codigo in TORMENTA:
        motivo = "tormenta electrica"
    elif tope < 10 and bruto > tope:
        motivo = techo
    elif penalizaciones:
        motivo = min(penalizaciones, key=lambda x: x[1])[0]
    else:
        motivo = "sin penalizaciones"

    return {
        "fecha": dia["time"],
        "puntaje": puntaje,
        "veredicto": veredicto(puntaje),
        "motivo": motivo,
        "bruto": bruto,
        "tope": tope,
        "detalle": detalle,
        "condicion": dia.get("condicion", f"codigo {codigo}"),
        "datos": dia,
    }


def veredicto(puntaje: int) -> str:
    return "Ideal" if puntaje >= 8 else "Aceptable" if puntaje >= 5 else "Evitar"


def confianza(indice_dia: int) -> str:
    """indice_dia: 1 = hoy. Compartido por las tres skills (seccion de confianza)."""
    return "alta" if indice_dia <= 3 else "media" if indice_dia <= 7 else "baja"


def que_llevar(dia: dict) -> list[str]:
    cosas = []
    if dia["precipitation_probability_max"] >= 40 or dia["precipitation_sum"] >= 1:
        cosas.append("impermeable")
    if dia["temperature_2m_max"] >= 28:
        cosas.append("agua, gorra y protector solar")
    if dia["temperature_2m_min"] < 12:
        cosas.append("capa de abrigo")
    if dia["wind_speed_10m_max"] >= 30:
        cosas.append("cortavientos")
    return cosas


# ══════════════════════════════════════════════════════════════════════════════
# 2. Riego agricola (skills/riego-agricola)
# ══════════════════════════════════════════════════════════════════════════════

# Kc medio, umbral mm/dia, Kc por etapa y profundidad de raices (m).
CULTIVOS: dict[str, dict[str, Any]] = {
    "maiz": {"kc_medio": 1.2, "umbral_mm": 3.0, "kc_etapa": {"ini": 0.3, "med": 1.2, "fin": 0.6}, "raices_m": 1.0},
    "tomate": {"kc_medio": 1.15, "umbral_mm": 2.5, "kc_etapa": {"ini": 0.4, "med": 1.15, "fin": 0.8}, "raices_m": 0.8},
    "papa": {"kc_medio": 1.15, "umbral_mm": 2.5, "kc_etapa": {"ini": 0.5, "med": 1.15, "fin": 0.75}, "raices_m": 0.5},
    "trigo": {"kc_medio": 1.15, "umbral_mm": 2.0, "kc_etapa": {"ini": 0.3, "med": 1.15, "fin": 0.3}, "raices_m": 1.0},
    "cereal": {"kc_medio": 1.15, "umbral_mm": 2.0, "kc_etapa": {"ini": 0.3, "med": 1.15, "fin": 0.3}, "raices_m": 1.0},
    "cana": {"kc_medio": 1.25, "umbral_mm": 4.0, "kc_etapa": {"ini": 0.4, "med": 1.25, "fin": 0.75}, "raices_m": 1.5},
    "caña": {"kc_medio": 1.25, "umbral_mm": 4.0, "kc_etapa": {"ini": 0.4, "med": 1.25, "fin": 0.75}, "raices_m": 1.5},
    "cafe": {"kc_medio": 1.05, "umbral_mm": 2.0, "kc_etapa": {"ini": 0.9, "med": 1.05, "fin": 0.9}, "raices_m": 1.0},
    "café": {"kc_medio": 1.05, "umbral_mm": 2.0, "kc_etapa": {"ini": 0.9, "med": 1.05, "fin": 0.9}, "raices_m": 1.0},
    "pasto": {"kc_medio": 1.0, "umbral_mm": 3.5, "kc_etapa": {"ini": 0.4, "med": 1.0, "fin": 0.8}, "raices_m": 0.6},
    "pastoreo": {"kc_medio": 1.0, "umbral_mm": 3.5, "kc_etapa": {"ini": 0.4, "med": 1.0, "fin": 0.8}, "raices_m": 0.6},
    "hortalizas": {"kc_medio": 1.0, "umbral_mm": 2.0, "kc_etapa": {"ini": 0.5, "med": 1.0, "fin": 0.95}, "raices_m": 0.3},
    "citricos": {"kc_medio": 0.9, "umbral_mm": 2.5, "kc_etapa": {"ini": 0.6, "med": 0.9, "fin": 0.65}, "raices_m": 1.2},
    "frutales": {"kc_medio": 0.9, "umbral_mm": 2.5, "kc_etapa": {"ini": 0.6, "med": 0.9, "fin": 0.65}, "raices_m": 1.2},
}

CULTIVO_DEFECTO = {"kc_medio": 1.0, "umbral_mm": 2.5, "kc_etapa": {"ini": 0.5, "med": 1.0, "fin": 0.8}, "raices_m": 0.6}


def _riego_doy(fecha: str) -> int:
    """Dia del ano (1-366) desde 'YYYY-MM-DD'."""
    try:
        y, m, d = map(int, fecha.split("-")[:3])
        dias_mes = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
        bisiesto = 1 if m > 2 and (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 0
        return dias_mes[m - 1] + d + bisiesto
    except (ValueError, TypeError, IndexError):
        return 180  # fallback ~junio


def _riego_ra(lat: float | None, doy: int) -> float:
    """Radiacion extraterrestre Ra (MJ/m2/dia), FAO-56 ec. 21. Sin lat, 20."""
    if lat is None:
        return 20.0
    lat_rad = math.radians(lat)
    dr = 1 + 0.033 * math.cos(2 * math.pi * doy / 365)
    delta = 0.409 * math.sin(2 * math.pi * doy / 365 - 1.39)
    ws = math.acos(-math.tan(lat_rad) * math.tan(delta))
    ra = (24 * 60 / math.pi) * 0.0820 * dr * (
        ws * math.sin(lat_rad) * math.sin(delta) + math.cos(lat_rad) * math.cos(delta) * math.sin(ws)
    )
    return max(0.0, ra)


def _riego_et0(t_max: float, t_min: float, lat: float | None, fecha: str) -> float:
    """ET0 (mm/dia) por Hargreaves-Samani. Ra se convierte a mm/dia con 0.408."""
    t_media = (t_max + t_min) / 2
    ra_mm = _riego_ra(lat, _riego_doy(fecha)) * 0.408
    et0 = 0.0023 * (t_max - t_min) ** 0.5 * (t_media + 17.8) * ra_mm
    return max(0.0, round(et0, 2))


def _riego_ajuste_viento(et0: float, v_max: float) -> tuple[float, str]:
    if v_max < 10:
        return round(et0 * 0.95, 2), "viento <10 km/h: -5%"
    if v_max <= 30:
        return et0, "viento 10-30 km/h: sin ajuste"
    return round(et0 * 1.1, 2), "viento >30 km/h: +10%"


def _riego_ajuste_humedad(et0: float, hr_media: float | None) -> tuple[float, str]:
    if hr_media is None:
        return et0, "HR no disponible: sin ajuste"
    if hr_media > 80:
        return round(et0 * 0.9, 2), "HR >80%: -10%"
    if hr_media >= 60:
        return et0, "HR 60-80%: sin ajuste"
    return round(et0 * 1.1, 2), "HR <60%: +10%"


def _riego_lluvia_efectiva(prob: float, mm: float) -> tuple[float, str]:
    if prob < 30 or mm < 2:
        return 0.0, f"prob {prob:.0f}% <30% o mm {mm:.1f} <2 → Pe=0"
    pe = round(min(mm, 10.0), 1)
    return pe, f"prob {prob:.0f}% ≥30% y mm {mm:.1f} ≥2 → Pe=min({mm:.1f},10)={pe:.1f}"


def _riego_cultivo(cultivo: str) -> dict[str, Any]:
    return CULTIVOS.get(cultivo.lower().strip(), CULTIVO_DEFECTO)


def _riego_kc(params: dict[str, Any], etapa: str | None) -> float:
    if etapa:
        e = etapa.lower().strip()
        if e in params["kc_etapa"]:
            return params["kc_etapa"][e]
    return params["kc_medio"]


def _riego_momento(t_max: float, v_max: float) -> tuple[str, str]:
    if t_max >= 30:
        return "mañana (antes 10h)", f"T_max {t_max:.0f}°C ≥30: evita evaporación"
    if v_max >= 25:
        return "mañana temprano", f"viento {v_max:.0f} km/h ≥25: deriva menor"
    if t_max < 20:
        return "tarde (después 16h)", f"T_max {t_max:.0f}°C <20: evita hongos nocturnos"
    return "mañana", "defecto: mañana"


def _riego_humedad_suelo(dias_desde_lluvia: int, etc: float, tipo_suelo: str = "franco") -> int:
    perdida = {"arena": 15, "franco": 10, "arcilla": 7}.get(tipo_suelo.lower(), 10)
    return max(0, min(100, round(100 - dias_desde_lluvia * perdida - etc * 2)))


@dataclass
class ResultadoRiego:
    regar: bool
    lamina_mm: float
    momento: str
    motivo: str
    et0: float
    et0_ajustada: float
    pe: float
    necesidad_neta: float
    umbral: float
    cultivo_usado: str
    kc_usado: float
    humedad_suelo_pct: int
    detalle: list[tuple[str, float]]


def evaluar_riego(
    dia: dict[str, Any],
    cultivo: str = "generico",
    etapa: str | None = None,
    lat: float | None = None,
    tipo_suelo: str = "franco",
    dias_desde_lluvia: int = 3,
) -> ResultadoRiego:
    """Evalua un dia del pronostico y devuelve la decision de riego."""
    t_max = float(dia.get("temperature_2m_max", 25))
    t_min = float(dia.get("temperature_2m_min", 15))
    prob = float(dia.get("precipitation_probability_max", 0))
    mm = float(dia.get("precipitation_sum", 0))
    v_max = float(dia.get("wind_speed_10m_max", 15))
    hr = dia.get("relative_humidity_2m_mean")
    hr_media = float(hr) if hr is not None else None
    fecha = dia.get("time", "2026-06-15")

    params = _riego_cultivo(cultivo)
    kc = _riego_kc(params, etapa)
    umbral = params["umbral_mm"]
    cultivo_usado = cultivo if cultivo.lower() in CULTIVOS else "genérico (tabla por defecto)"

    et0_base = _riego_et0(t_max, t_min, lat, fecha)
    et0_viento, mot_viento = _riego_ajuste_viento(et0_base, v_max)
    et0_final, mot_hum = _riego_ajuste_humedad(et0_viento, hr_media)
    etc = round(et0_final * kc, 2)
    pe, mot_pe = _riego_lluvia_efectiva(prob, mm)
    necesidad = round(etc - pe, 2)

    regar = necesidad > umbral
    lamina = round(max(0.0, necesidad), 1) if regar else 0.0
    momento, _ = _riego_momento(t_max, v_max)
    hum_suelo = _riego_humedad_suelo(dias_desde_lluvia, etc, tipo_suelo)

    op = ">" if regar else "≤"
    motivo = f"ETc {etc:.1f} mm − Pe {pe:.1f} mm = {necesidad:.1f} mm {op} umbral {umbral:.1f} mm ({cultivo_usado})"
    detalle = [
        ("ET₀ base (Hargreaves)", et0_base),
        (f"Ajuste viento ({mot_viento.split(':')[0]})", round(et0_viento - et0_base, 2)),
        (f"Ajuste HR ({mot_hum.split(':')[0]})", round(et0_final - et0_viento, 2)),
        (f"ETc = ET₀ · Kc ({kc:.2f})", round(etc - et0_final, 2)),
        (f"Lluvia efectiva Pe ({mot_pe.split('→')[0].strip()})", -pe),
    ]

    return ResultadoRiego(
        regar=regar,
        lamina_mm=lamina,
        momento=momento,
        motivo=motivo,
        et0=et0_base,
        et0_ajustada=et0_final,
        pe=pe,
        necesidad_neta=necesidad,
        umbral=umbral,
        cultivo_usado=cultivo_usado,
        kc_usado=kc,
        humedad_suelo_pct=hum_suelo,
        detalle=detalle,
    )


# ══════════════════════════════════════════════════════════════════════════════
# 3. Ventana de construccion (skills/ventana-construccion)
# ══════════════════════════════════════════════════════════════════════════════

WX_DUROS_GENERALES = {95, 96, 99, 71, 73, 75, 77, 85, 86, 45, 48}
WX_AVISO_GENERALES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}

# Cada criterio: (descripcion, predicado(dia)->bool, es_duro). True = falla (malo).
FAENA_CRITERIOS: dict[str, list[tuple[str, Callable[[dict[str, Any]], bool], bool]]] = {
    "general": [
        ("temp_max >35", lambda d: d["t_max"] > 35, True),
        ("temp_min <5", lambda d: d["t_min"] < 5, True),
        ("lluv_prob >=60", lambda d: d["lluv_prob"] >= 60, True),
        ("lluv_mm >=5", lambda d: d["lluv_mm"] >= 5, True),
        ("viento >=50", lambda d: d["viento"] >= 50, True),
        ("hr >90", lambda d: d.get("hr", 50) > 90, True),
        ("wx tormentas/nieve/niebla", lambda d: d["wx"] in WX_DUROS_GENERALES, True),
        ("temp_max >30", lambda d: d["t_max"] > 30, False),
        ("temp_min <10", lambda d: d["t_min"] < 10, False),
        ("lluv_prob >=30", lambda d: d["lluv_prob"] >= 30, False),
        ("lluv_mm >=1", lambda d: d["lluv_mm"] >= 1, False),
        ("viento >=30", lambda d: d["viento"] >= 30, False),
        ("hr >80", lambda d: d.get("hr", 50) > 80, False),
        ("wx lluvias débiles", lambda d: d["wx"] in WX_AVISO_GENERALES, False),
    ],
    "hormigon": [
        ("hormigon: temp_max >30", lambda d: d["t_max"] > 30, True),
        ("hormigon: temp_min <5", lambda d: d["t_min"] < 5, True),
        ("hormigon: lluv_prob >=30", lambda d: d["lluv_prob"] >= 30, True),
        ("hormigon: viento >=30", lambda d: d["viento"] >= 30, True),
        ("hormigon: hr <40", lambda d: d.get("hr", 50) < 40, True),
        ("hormigon: temp_max >25", lambda d: d["t_max"] > 25, False),
        ("hormigon: temp_min <10", lambda d: d["t_min"] < 10, False),
        ("hormigon: lluv_prob >=15", lambda d: d["lluv_prob"] >= 15, False),
        ("hormigon: viento >=20", lambda d: d["viento"] >= 20, False),
        ("hormigon: hr <50", lambda d: d.get("hr", 50) < 50, False),
    ],
    "pintura": [
        ("pintura: temp_max >35", lambda d: d["t_max"] > 35, True),
        ("pintura: temp_min <10", lambda d: d["t_min"] < 10, True),
        ("pintura: lluv_prob >=20", lambda d: d["lluv_prob"] >= 20, True),
        ("pintura: hr >80", lambda d: d.get("hr", 50) > 80, True),
        ("pintura: viento >=40", lambda d: d["viento"] >= 40, True),
        ("pintura: temp_max >30", lambda d: d["t_max"] > 30, False),
        ("pintura: temp_min <15", lambda d: d["t_min"] < 15, False),
        ("pintura: lluv_prob >=10", lambda d: d["lluv_prob"] >= 10, False),
        ("pintura: hr >70", lambda d: d.get("hr", 50) > 70, False),
        ("pintura: viento >=25", lambda d: d["viento"] >= 25, False),
        ("pintura: rocio noche hr>85", lambda d: d.get("hr_noche", d.get("hr", 50)) > 85, False),
    ],
    "techumbre": [
        ("techumbre: lluv_prob >=15", lambda d: d["lluv_prob"] >= 15, True),
        ("techumbre: viento >=40", lambda d: d["viento"] >= 40, True),
        ("techumbre: temp_max >35", lambda d: d["t_max"] > 35, True),
        ("techumbre: temp_max >30", lambda d: d["t_max"] > 30, False),
        ("techumbre: viento >=25", lambda d: d["viento"] >= 25, False),
        ("techumbre: hr >80", lambda d: d.get("hr", 50) > 80, False),
    ],
    "excavacion": [
        ("excavacion: lluv_mm_dia_ant >=10", lambda d: d["lluv_mm"] + d.get("lluv_mm_ant", 0) >= 10, True),
        ("excavacion: lluv_prob >=50", lambda d: d["lluv_prob"] >= 50, True),
        ("excavacion: temp_min <0", lambda d: d["t_min"] < 0, True),
        ("excavacion: lluv_mm_dia_ant >=5", lambda d: d["lluv_mm"] + d.get("lluv_mm_ant", 0) >= 5, False),
        ("excavacion: lluv_prob >=30", lambda d: d["lluv_prob"] >= 30, False),
        ("excavacion: viento >=40", lambda d: d["viento"] >= 40, False),
        ("excavacion: temp_min <5", lambda d: d["t_min"] < 5, False),
    ],
    "albanileria": [
        ("albanileria: temp_max >30", lambda d: d["t_max"] > 30, True),
        ("albanileria: temp_min <5", lambda d: d["t_min"] < 5, True),
        ("albanileria: lluv_prob >=40", lambda d: d["lluv_prob"] >= 40, True),
        ("albanileria: hr <40", lambda d: d.get("hr", 50) < 40, True),
        ("albanileria: viento >=30", lambda d: d["viento"] >= 30, True),
        ("albanileria: temp_max >25", lambda d: d["t_max"] > 25, False),
        ("albanileria: temp_min <10", lambda d: d["t_min"] < 10, False),
        ("albanileria: lluv_prob >=20", lambda d: d["lluv_prob"] >= 20, False),
        ("albanileria: hr <50", lambda d: d.get("hr", 50) < 50, False),
        ("albanileria: viento >=20", lambda d: d["viento"] >= 20, False),
    ],
    "gruas": [
        ("gruas: viento >=45", lambda d: d["viento"] >= 45, True),
        ("gruas: lluv_prob >=60", lambda d: d["lluv_prob"] >= 60, True),
        ("gruas: wx tormenta/niebla", lambda d: d["wx"] in {95, 96, 99, 45, 48}, True),
        ("gruas: viento >=30", lambda d: d["viento"] >= 30, False),
        ("gruas: lluv_prob >=30", lambda d: d["lluv_prob"] >= 30, False),
        ("gruas: temp_max >35", lambda d: d["t_max"] > 35, False),
    ],
}

MEDIDAS_FAENA: dict[str, list[str]] = {
    "hormigon": [
        "Aditivos retardantes/aceleradores según temperatura",
        "Lonas plásticas para proteger superficie fresca",
        "Curado húmedo continuo (mín 7 días)",
        "Barreras cortaviento si viento >20 km/h",
    ],
    "pintura": [
        "Aplicar en horas de menor temperatura (mañana)",
        "Evitar pintar si HR nocturna >85% (rocío)",
        "Usar productos formulados para baja temp / alta HR",
        "Buena ventilación sin corrientes directas",
    ],
    "techumbre": [
        "Anclar todos los elementos al finalizar cada jornada",
        "No subir paneles/membranas si viento >25 km/h",
        "Tener lonas de emergencia a mano",
        "Revisar solapes y fijaciones tras viento fuerte",
    ],
    "excavacion": [
        "Entibaciones y apuntalamientos según normativa",
        "Sistema de bombeo listo si hay riesgo de agua",
        "No abrir zanjas nuevas si lluvia >5 mm prevista",
        "Controlar estabilidad taludes tras cada lluvia",
    ],
    "albanileria": [
        "Humedecer ladrillos/bloques antes de colocar",
        "Aditivos retención agua en mortero (cal, plastificantes)",
        "Proteger muros frescos con lonas si lluvia",
        "Evitar trabajo en horas de sol directo intenso",
    ],
    "gruas": [
        "Anemómetro en pluma de grúa (obligatorio)",
        "Plan de izado con límites de viento por carga",
        "No izar si rachas >45 km/h o viento sostenido >35 km/h",
        "Suspender si visibilidad <200 m o tormenta",
    ],
}


def _obra_normaliza(dia: dict[str, Any], lluv_mm_ant: float = 0.0) -> dict[str, Any]:
    hr = dia.get("relative_humidity_2m_mean")
    return {
        "t_max": float(dia.get("temperature_2m_max", 20)),
        "t_min": float(dia.get("temperature_2m_min", 10)),
        "lluv_prob": float(dia.get("precipitation_probability_max", 0)),
        "lluv_mm": float(dia.get("precipitation_sum", 0)),
        "lluv_mm_ant": lluv_mm_ant,
        "viento": float(dia.get("wind_speed_10m_max", 10)),
        "hr": float(hr) if hr is not None else 60.0,
        "hr_noche": float(hr) if hr is not None else 70.0,  # proxy
        "wx": int(dia.get("weather_code", 0)),
    }


@dataclass
class ResultadoConstruccion:
    viable: bool
    riesgo: str  # "bajo" | "medio" | "alto" | "—"
    etiqueta: str
    motivo: str
    medidas: list[str]
    duros_fallados: list[str]
    avisos_fallados: list[str]
    faena: str


def evaluar_construccion(dia: dict[str, Any], faena: str = "general", lluv_mm_ant: float = 0.0) -> ResultadoConstruccion:
    """Evalua un dia para una faena. Una faena desconocida usa solo criterios generales."""
    faena_key = faena.lower().strip()
    if faena_key not in FAENA_CRITERIOS:
        faena_key = "general"

    d = _obra_normaliza(dia, lluv_mm_ant)
    duros, avisos = [], []
    for desc, fn, es_duro in FAENA_CRITERIOS["general"] + FAENA_CRITERIOS[faena_key]:
        if fn(d):
            (duros if es_duro else avisos).append(desc)

    if duros:
        viable, riesgo, etiqueta, motivo = False, "—", "NO VIABLE", duros[0]
    else:
        viable = True
        n = len(avisos)
        riesgo = "bajo" if n == 0 else "medio" if n <= 2 else "alto"
        etiqueta = f"VIABLE · riesgo {riesgo}"
        motivo = avisos[0] if avisos else "todos los criterios cumplidos"

    medidas = MEDIDAS_FAENA.get(faena_key, []) if viable and riesgo != "bajo" else []
    return ResultadoConstruccion(viable, riesgo, etiqueta, motivo, medidas, duros, avisos, faena_key)


def mejor_dia_construccion(
    dias: list[dict[str, Any]], faena: str = "general"
) -> tuple[int | None, list[ResultadoConstruccion]]:
    """Indice del mejor dia (viable de menor riesgo; si no hay, el menos malo) y resultados."""
    resultados = [
        evaluar_construccion(dia, faena, float(dias[i - 1].get("precipitation_sum", 0)) if i else 0.0)
        for i, dia in enumerate(dias)
    ]

    viables = [(i, r) for i, r in enumerate(resultados) if r.viable]
    if viables:
        orden = {"bajo": 0, "medio": 1, "alto": 2}
        return min(viables, key=lambda par: orden[par[1].riesgo])[0], resultados

    return min(
        enumerate(resultados), key=lambda par: (len(par[1].duros_fallados), len(par[1].avisos_fallados))
    )[0], resultados
