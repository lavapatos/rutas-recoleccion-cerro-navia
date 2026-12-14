"""Cálculo de la página web. Usa sin cambios la heurística y la búsqueda local del repositorio."""
import glob
import json
import sys
from pathlib import Path

import folium
from branca.element import MacroElement, Template
from folium.plugins import AntPath

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "heuristica"))

from heuristica import REGLAS, cargar, construir, dijkstra, revisar  # noqa: E402
from busqueda_local import mejorar, rutas_de  # noqa: E402

LIMITE_S = 120.0
ETQ_ROLES = ("etq_ida", "etq_vuelta")
TASA_INFORME = 1.185  # kg por persona al día, Sección III-C del informe
CLAROS = ["#2166ac", "#e67814", "#2e8b57", "#803ca0"]
OSCUROS = ["#08306b", "#8c3b00", "#145028", "#461464"]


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
    `fin` es la cantidad de movimientos hechos al terminar la fila."""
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
                          "Metros": m["costo_m"], "Kilos": m["demanda_agregada_kg"]})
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
    b.style.cssText = 'background:#fff;border:2px solid rgba(0,0,0,0.3);padding:5px 9px;font:13px sans-serif;cursor:pointer';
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
    d.style.cssText = 'background:#fff;padding:8px 10px;font:12px sans-serif;line-height:20px;border:1px solid #d0d0cc';
    return d;
};
ley_{{ this.get_name() }}.addTo({{ this._parent.get_name() }});
{% endmacro %}
""")

    def __init__(self, viajes):
        super().__init__()
        self._name = "Leyenda"

        def linea(color, alto):
            return (f'<span style="display:inline-block;width:22px;height:{alto}px;background:{color};'
                    f'margin-right:7px;vertical-align:middle"></span>')

        def punto(relleno, borde):
            return (f'<span style="display:inline-block;width:9px;height:9px;border-radius:50%;'
                    f'background:{relleno};border:2px solid {borde};margin:0 11px 0 6px;'
                    f'vertical-align:middle"></span>')

        filas = [f"<div>{linea(CLAROS[(v - 1) % 4], 6)}Viaje {v}, recolecta</div>" for v in viajes]
        filas += [f"<div>{linea('#333', 2)}Pasa sin recolectar</div>",
                  f"<div>{punto('#fff', '#333')}Entra al sector</div>",
                  f"<div>{punto('#333', '#333')}Sale hacia la ETQ</div>",
                  f"<div>{punto('#dc143c', '#dc143c')}Camión</div>"]
        self.html = json.dumps("".join(filas))


def mapa(geo, recorrido, hasta, acercar=False):
    """Mapa de Leaflet: la ruta hecha hasta el movimiento `hasta`, su sentido y el camión."""
    def ll(puntos):
        return [[p[1], p[0]] for p in puntos]

    lons = [p[0] for p in geo["nodos"].values()]
    lats = [p[1] for p in geo["nodos"].values()]
    limites = [[min(lats), min(lons)], [max(lats), max(lons)]]
    hecho = recorrido[:hasta]
    camion = geo["nodos"][hecho[-1]["a"]] if hecho else None
    centro = [camion[1], camion[0]] if (acercar and camion) else \
        [(min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2]
    m = folium.Map(location=centro, tiles=None, zoom_start=18 if (acercar and camion) else 16,
                   control_scale=True)
    folium.TileLayer("OpenStreetMap").add_to(m)
    m.get_root().header.add_child(folium.Element(
        "<style>.leaflet-tile-pane{filter:grayscale(1) brightness(1.08) contrast(0.85)}"
        ".leaflet-bar a,.leaflet-bar{border-radius:0!important}</style>"))
    if not (acercar and camion):
        m.fit_bounds(limites)
    BotonCentrar(limites).add_to(m)
    Leyenda(sorted({mv["viaje"] for mv in recorrido})).add_to(m)
    for a in geo["arcos"].values():
        folium.PolyLine(ll(a["puntos"]), color="#8a8a8a", weight=1.5, opacity=0.7).add_to(m)

    for k, mv in enumerate(hecho, start=1):
        if mv["modo"] == "servicio":
            folium.PolyLine(ll(geo["arcos"][mv["arco_id"]]["puntos"]),
                            color=CLAROS[(mv["viaje"] - 1) % 4], weight=7, opacity=0.9,
                            tooltip=f"Viaje {mv['viaje']}: "
                                    f"{geo['arcos'][mv['arco_id']]['nombre']}, recolecta").add_to(m)
    for k, mv in enumerate(hecho, start=1):
        if mv["modo"] != "servicio":
            folium.PolyLine(ll(geo["arcos"][mv["arco_id"]]["puntos"]),
                            color=OSCUROS[(mv["viaje"] - 1) % 4], weight=3,
                            tooltip=f"Viaje {mv['viaje']}: "
                                    f"{geo['arcos'][mv['arco_id']]['nombre']}, pasa sin recolectar").add_to(m)

    # sentido de avance: una línea animada continua por viaje
    for v in sorted({mv["viaje"] for mv in hecho}):
        camino = []
        for mv in hecho:
            if mv["viaje"] == v:
                for p in ll(geo["arcos"][mv["arco_id"]]["puntos"]):
                    if not camino or camino[-1] != p:
                        camino.append(p)
        if len(camino) > 1:
            AntPath(camino, color=OSCUROS[(v - 1) % 4], pulse_color="#ffffff", weight=2.5,
                    delay=1200, dash_array=[8, 24], opacity=0.9).add_to(m)

    for i, mv in enumerate(recorrido):
        c = OSCUROS[(mv["viaje"] - 1) % 4]
        if i == 0 or recorrido[i - 1]["viaje"] != mv["viaje"]:
            lon, lat = geo["nodos"][mv["de"]]
            folium.CircleMarker([lat, lon], radius=8, color=c, weight=3, fill=True, fill_color="#ffffff",
                                fill_opacity=1, tooltip=f"Viaje {mv['viaje']}: entra al sector").add_to(m)
        if i + 1 == len(recorrido) or recorrido[i + 1]["viaje"] != mv["viaje"]:
            lon, lat = geo["nodos"][mv["a"]]
            folium.CircleMarker([lat, lon], radius=8, color=c, weight=3, fill=True, fill_color=c,
                                fill_opacity=1, tooltip=f"Viaje {mv['viaje']}: sale hacia la ETQ").add_to(m)
    if camion:
        folium.CircleMarker([camion[1], camion[0]], radius=11, color="#ffffff", weight=3, fill=True,
                            fill_color="#dc143c", fill_opacity=1, tooltip="Camión").add_to(m)
    return m
