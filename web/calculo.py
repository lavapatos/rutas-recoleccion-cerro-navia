"""Cálculo de la página web. Usa sin cambios la heurística y la búsqueda local del repositorio."""
import glob
import json
import sys
from pathlib import Path

import folium
from branca.element import MacroElement, Template

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "heuristica"))

from heuristica import REGLAS, cargar, construir, dijkstra, revisar  # noqa: E402
from busqueda_local import mejorar, rutas_de  # noqa: E402

LIMITE_S = 120.0
ETQ_ROLES = ("etq_ida", "etq_vuelta")
TASA_INFORME = 1.185  # kg por persona al día, Sección III-C del informe
COLORES = ["#1f5f8b", "#c4552d", "#5f7a2e", "#7a5c99"]
TEXTO = "#24292f"
CADA = 25  # número en el mapa cada tantos pasos


def preparar():
    """Carga la instancia, calcula los caminos más cortos y lee los óptimos de HiGHS."""
    inst, arcos, adyacencia, tareas, opciones, nodos = cargar(str(RAIZ / "datos" / "instancia_A03.json"))
    dist, ant = {1: {}, 2: {}}, {1: {}, 2: {}}
    for v in (1, 2):
        for o in sorted(nodos):
            dist[v][o], ant[v][o] = dijkstra(o, arcos, adyacencia, nodos, v)
    optimo = {}
    for r in glob.glob(str(RAIZ / "modelo_exacto" / "resultados_optimos" / "*.json")):
        d = json.load(open(r, encoding="utf-8"))
        if d["highs"]["estado"] == "Optimal":
            c = inst["corridas"][d["corrida"] - 1]
            optimo[(c["horizonte"], c["capacidad_kg"])] = d["highs"]["objetivo_m"]
    geo = json.load(open(RAIZ / "datos" / "geometria_A03.json", encoding="utf-8"))
    return {"arcos": arcos, "tareas": tareas, "opciones": opciones, "dist": dist, "ant": ant,
            "optimo": optimo, "geo": geo}


def basura(d, horizonte, tasa):
    """Basura por tramo. Es proporcional a la tasa por persona (ecuación de la Sección III-C)."""
    f = tasa / TASA_INFORME
    return {s: {**t, horizonte: t[horizonte] * f} for s, t in d["tareas"].items()}


def resolver(d, horizonte, capacidad, tasa=TASA_INFORME):
    """Mejor regla de la heurística y búsqueda local sobre ella, como en busqueda_local.py."""
    tareas = d["tareas"] if tasa == TASA_INFORME else basura(d, horizonte, tasa)
    base = (d["arcos"], tareas, d["opciones"])
    mejor = None
    for regla in REGLAS:
        res = construir(*base, horizonte, capacidad, regla, d["dist"], d["ant"])
        if not res["factible"] or not all(revisar(res, *base, horizonte, capacidad).values()):
            continue
        total = sum(m["costo_m"] for m in res["movimientos"])
        if mejor is None or total < mejor[0]:
            mejor = (total, regla, res)
    if mejor is None:
        return None
    total_h, regla, res = mejor
    movs = [[m["viaje"], m["arco_id"], m["modo"]] for m in res["movimientos"]]
    rutas = rutas_de(movs, d["arcos"], len(res["viajes"]))
    fin = mejorar(*base, horizonte, capacidad, d["dist"], d["ant"], rutas, LIMITE_S)
    mv = fin["movimientos"]
    etq = sum(m["costo_m"] for m in mv if m["rol"] in ETQ_ROLES)
    recolectando = sum(m["costo_m"] for m in mv if m["rol"] not in ETQ_ROLES and m["modo"] == "servicio")
    viajes = [{"viaje": k, "tareas": len(fin["rutas"][k - 1]), "carga_kg": carga,
               "distancia_m": sum(m["costo_m"] for m in mv if m["viaje"] == k)}
              for k, carga in enumerate(fin["carga_kg"], start=1)]
    optimo = d["optimo"].get((horizonte, capacidad)) if tasa == TASA_INFORME else None
    return {"regla": regla, "heuristica_m": total_h, "total_m": fin["final_m"],
            "recolectando_m": recolectando, "sin_recolectar_m": fin["final_m"] - etq - recolectando,
            "etq_m": etq, "viajes": viajes, "movimientos": mv,
            "factible": all(fin["revisiones"].values()), "convergio": fin["convergio"],
            "optimo_m": optimo, "basura_total_kg": sum(t[horizonte] for t in tareas.values()),
            "tramo_mayor_kg": max(t[horizonte] for t in tareas.values())}


def pasos(movimientos, viaje=None):
    """Movimientos dentro del sector, en el orden en que el camión los hace."""
    return [m for m in movimientos if m["rol"] not in ETQ_ROLES and (viaje is None or m["viaje"] == viaje)]


def itinerario(geo, recorrido):
    """Calles en orden. Une los tramos seguidos de una misma calle con la misma acción.
    `inicio` y `fin` delimitan los movimientos de la fila dentro de `recorrido`."""
    filas = []
    for k, m in enumerate(recorrido, start=1):
        calle = geo["arcos"][m["arco_id"]]["nombre"]
        accion = "recolecta" if m["modo"] == "servicio" else "pasa sin recolectar"
        if filas and filas[-1]["Viaje"] == m["viaje"] and filas[-1]["Calle"] == calle \
                and filas[-1]["Acción"] == accion:
            filas[-1]["Metros"] += m["costo_m"]
            filas[-1]["Kilos"] += m["demanda_agregada_kg"]
        else:
            filas.append({"Viaje": m["viaje"], "Calle": calle, "Acción": accion,
                          "Metros": m["costo_m"], "Kilos": m["demanda_agregada_kg"], "inicio": k - 1})
        filas[-1]["fin"] = k
        filas[-1]["carga"] = m["carga_despues_kg"]
    return filas


class BotonCentrar(MacroElement):
    """Botón dentro del mapa que vuelve a encuadrar todo el sector."""
    _template = Template("""
{% macro script(this, kwargs) %}
var ctl_{{ this.get_name() }} = L.control({position: 'topleft'});
ctl_{{ this.get_name() }}.onAdd = function () {
    var b = L.DomUtil.create('button');
    b.innerHTML = 'Centrar mapa';
    b.style.cssText = 'background:#fff;border:1px solid #17496b;color:#17496b;padding:5px 9px;font:13px sans-serif;cursor:pointer';
    L.DomEvent.disableClickPropagation(b);
    b.onclick = function () { {{ this._parent.get_name() }}.fitBounds({{ this.limites }}); };
    return b;
};
ctl_{{ this.get_name() }}.addTo({{ this._parent.get_name() }});
{% endmacro %}
""")

    def __init__(self, limites):
        super().__init__()
        self._name = "BotonCentrar"
        self.limites = json.dumps(limites)


class Leyenda(MacroElement):
    """Leyenda chica en la esquina inferior derecha del mapa."""
    _template = Template("""
{% macro script(this, kwargs) %}
var ley_{{ this.get_name() }} = L.control({position: 'bottomright'});
ley_{{ this.get_name() }}.onAdd = function () {
    var d = L.DomUtil.create('div');
    d.innerHTML = {{ this.html }};
    d.style.cssText = 'background:#fff;padding:8px 10px;font:12px sans-serif;line-height:20px;border:1px solid #dddad2;color:#24292f';
    return d;
};
ley_{{ this.get_name() }}.addTo({{ this._parent.get_name() }});
{% endmacro %}
""")

    def __init__(self, viajes):
        super().__init__()
        self._name = "Leyenda"

        def linea(color, alto, op=1):
            return (f'<span style="display:inline-block;width:22px;height:{alto}px;background:{color};'
                    f'opacity:{op};margin-right:7px;vertical-align:middle"></span>')

        def punto(relleno, borde, texto=""):
            return (f'<span style="display:inline-flex;align-items:center;justify-content:center;width:16px;'
                    f'height:16px;border-radius:50%;background:{relleno};border:2px solid {borde};color:#fff;'
                    f'font:600 8px sans-serif;margin:0 9px 0 3px;vertical-align:middle">{texto}</span>')

        filas = [f"<div>{linea(COLORES[(v - 1) % 4], 6)}Viaje {v}, recolecta</div>" for v in viajes]
        filas += [f"<div>{linea(TEXTO, 2, .6)}Pasa sin recolectar</div>",
                  f"<div>{punto(TEXTO, '#fff', CADA)}Paso del itinerario</div>",
                  f"<div>{punto('#fff', TEXTO)}Camión</div>"]
        self.html = json.dumps("".join(filas))


def _numero(m, lonlat, texto, color, tam=24):
    folium.Marker([lonlat[1], lonlat[0]], icon=folium.DivIcon(
        icon_size=(tam, tam), icon_anchor=(tam // 2, tam // 2),
        html=(f'<div style="width:{tam}px;height:{tam}px;border-radius:50%;background:{color};color:#fff;'
              f'font:600 11px sans-serif;display:flex;align-items:center;justify-content:center;'
              f'border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.4)">{texto}</div>'))).add_to(m)


def mapa(geo, recorrido, filas, paso, acercar=False):
    """Mapa de Leaflet con la ruta hecha hasta la fila `paso` del itinerario."""
    def ll(puntos):
        return [[p[1], p[0]] for p in puntos]

    lons = [p[0] for p in geo["nodos"].values()]
    lats = [p[1] for p in geo["nodos"].values()]
    limites = [[min(lats), min(lons)], [max(lats), max(lons)]]
    hecho = recorrido[:filas[paso - 1]["fin"]]
    camion = geo["nodos"][hecho[-1]["a"]]
    if acercar:
        m = folium.Map(location=[camion[1], camion[0]], tiles=None, zoom_start=18)
    else:
        m = folium.Map(tiles=None)
        m.fit_bounds(limites)
    folium.TileLayer("OpenStreetMap").add_to(m)
    m.get_root().header.add_child(folium.Element(
        "<style>.leaflet-tile-pane{filter:grayscale(1) brightness(1.1) contrast(.8)}"
        ".leaflet-bar a,.leaflet-bar{border-radius:0!important}</style>"))
    BotonCentrar(limites).add_to(m)
    Leyenda(sorted({mv["viaje"] for mv in recorrido})).add_to(m)
    for a in geo["arcos"].values():
        folium.PolyLine(ll(a["puntos"]), color="#9aa3ad", weight=1.2, opacity=0.6).add_to(m)

    for mv in hecho:
        if mv["modo"] == "servicio":
            folium.PolyLine(ll(geo["arcos"][mv["arco_id"]]["puntos"]), color=COLORES[(mv["viaje"] - 1) % 4],
                            weight=5, tooltip=f"Viaje {mv['viaje']}: "
                                              f"{geo['arcos'][mv['arco_id']]['nombre']}, recolecta").add_to(m)
    for mv in hecho:
        if mv["modo"] != "servicio":
            folium.PolyLine(ll(geo["arcos"][mv["arco_id"]]["puntos"]), color=COLORES[(mv["viaje"] - 1) % 4],
                            weight=2, opacity=0.55,
                            tooltip=f"Viaje {mv['viaje']}: "
                                    f"{geo['arcos'][mv['arco_id']]['nombre']}, pasa sin recolectar").add_to(m)

    from folium.plugins import AntPath
    for v in sorted({mv["viaje"] for mv in hecho}):
        linea = []
        for mv in hecho:
            if mv["viaje"] != v:
                continue
            pts = ll(geo["arcos"][mv["arco_id"]]["puntos"])
            de = geo["nodos"][mv["de"]]
            if (pts[0][0] - de[1]) ** 2 + (pts[0][1] - de[0]) ** 2 > (pts[-1][0] - de[1]) ** 2 + (pts[-1][1] - de[0]) ** 2:
                pts = pts[::-1]
            linea += pts
        AntPath(linea, color=COLORES[(v - 1) % 4], pulse_color="#ffffff", weight=3, opacity=1,
                delay=150, dash_array=[8, 16]).add_to(m)

    for k, fl in enumerate(filas[:paso], start=1):
        if k == 1 or k % CADA == 0:
            _numero(m, geo["nodos"][recorrido[fl["inicio"]]["de"]], k, TEXTO)
    folium.CircleMarker([camion[1], camion[0]], radius=10, color=TEXTO, weight=4, fill=True,
                        fill_color="#ffffff", fill_opacity=1, tooltip="Camión").add_to(m)
    return m
