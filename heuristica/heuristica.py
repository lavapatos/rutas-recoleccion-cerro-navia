"""Heurística constructiva sobre la instancia del modelo exacto.

Método del informe de avance, basado en Gelders y Cattrysse (1991) y descrito en la sección VI-B
del informe final:
  - Dijkstra respetando sentidos;
  - cinco reglas de desempate;
  - construcción de viajes;
  - revisiones.

Usa las mismas condiciones del modelo exacto (datos/instancia_A03.json):
  - la instalación es la ETQ, con los arcos etq_ida y etq_vuelta de la instancia;
  - en el primer viaje los arcos etq_ida cuestan 0 porque la base no se modela, igual que en
    modelo_exacto/modelo_flujo_carga.py;
  - la ETQ solo puede ser inicio o fin de un camino, nunca un paso intermedio, porque cada viaje
    sale y vuelve a la ETQ una sola vez;
  - capacidades y demandas de las 6 corridas de la instancia.
Revisión adicional: la distancia total recalculada con el costo del modelo exacto.

Uso, desde esta carpeta:
  python heuristica.py ../datos/instancia_A03.json resultados/resultado_heuristica.json ../modelo_exacto/resultados_optimos/*.json
Las referencias son los resultados de HiGHS (claves corrida y highs).
"""
import heapq
import json
import math
import sys
import time
from collections import defaultdict

TOLERANCIA = 1e-7
REGLAS = ["regreso cercano", "regreso lejano", "mayor demanda",
          "menor demanda", "regla combinada"]
ETQ = "ETQ"


def cargar(ruta):
    inst = json.load(open(ruta, encoding="utf-8"))
    arcos = inst["arcos"]
    adyacencia = defaultdict(list)
    for i, a in enumerate(arcos):
        adyacencia[a["de"]].append(i)
    for nodo in adyacencia:
        adyacencia[nodo].sort(key=lambda i: (arcos[i]["largo_m"], arcos[i]["id"]))
    indice_por_id = {a["id"]: i for i, a in enumerate(arcos)}
    tareas = {t["segmento"]: t for t in inst["tareas"]}
    opciones = {s: [indice_por_id[x] for x in t["arcos"]] for s, t in tareas.items()}
    nodos = set(inst["nodos"]) | {ETQ}
    return inst, arcos, adyacencia, tareas, opciones, nodos


def costo_arco(arco, viaje):
    if viaje == 1 and arco["rol"] == "etq_ida":
        return 0.0
    return arco["largo_m"]


def dijkstra(origen, arcos, adyacencia, nodos, viaje):
    distancias = {n: math.inf for n in nodos}
    anterior = {}
    distancias[origen] = 0.0
    cola = [(0.0, origen)]
    while cola:
        d, nodo = heapq.heappop(cola)
        if d > distancias[nodo] + TOLERANCIA:
            continue
        if nodo == ETQ and origen != ETQ:
            continue  # la ETQ no es paso intermedio
        for i in adyacencia.get(nodo, []):
            a = arcos[i]
            nd = d + costo_arco(a, viaje)
            if nd + TOLERANCIA < distancias[a["a"]]:
                distancias[a["a"]] = nd
                anterior[a["a"]] = i
                heapq.heappush(cola, (nd, a["a"]))
    return distancias, anterior


def reconstruir(origen, destino, anteriores, arcos):
    if origen == destino:
        return []
    actual, camino, vistos = destino, [], set()
    while actual != origen:
        if actual in vistos or actual not in anteriores:
            raise ValueError(f"no hay camino de {origen} a {destino}")
        vistos.add(actual)
        i = anteriores[actual]
        camino.append(i)
        actual = arcos[i]["de"]
    return camino[::-1]


def clave_desempate(regla, c, carga, capacidad):
    retorno, demanda = c["retorno_m"], c["demanda_kg"]
    estable = (c["segmento"], c["arco_id"])
    if regla == "regreso cercano":
        return (retorno, -demanda, *estable)
    if regla == "regreso lejano":
        return (-retorno, -demanda, *estable)
    if regla == "mayor demanda":
        return (-demanda, retorno, *estable)
    if regla == "menor demanda":
        return (demanda, retorno, *estable)
    if regla == "regla combinada":
        return (-retorno if carga < capacidad / 2 else retorno, -demanda, *estable)
    raise ValueError(regla)


def construir(arcos, tareas, opciones, col, capacidad, regla, dist, ant):
    """dist[v][o] y ant[v][o]: distancias y anteriores desde o con el costo del viaje v
    (v = 1 primer viaje, v = 2 los demás)."""
    pendientes = set(tareas)
    movimientos, viajes, n_viaje = [], [], 1

    def mover(i, modo, carga, dem):
        a = arcos[i]
        movimientos.append({"viaje": n_viaje, "arco_id": a["id"], "de": a["de"], "a": a["a"],
                            "segmento": a.get("segmento"), "rol": a["rol"], "modo": modo,
                            "costo_m": costo_arco(a, n_viaje), "demanda_agregada_kg": dem,
                            "carga_despues_kg": carga})

    while pendientes:
        v = 1 if n_viaje == 1 else 2
        posicion, carga, inicio, servidos = ETQ, 0.0, len(movimientos), 0
        while pendientes:
            candidatos = []
            for s in sorted(pendientes):
                dem = tareas[s][col]
                if carga + dem > capacidad + TOLERANCIA:
                    continue
                for i in opciones[s]:
                    a = arcos[i]
                    acceso = dist[v][posicion][a["de"]]
                    retorno = dist[v][a["a"]][ETQ]
                    if math.isfinite(acceso) and math.isfinite(retorno):
                        candidatos.append({"segmento": s, "indice_arco": i, "arco_id": a["id"],
                                           "acceso_m": acceso, "retorno_m": retorno,
                                           "demanda_kg": dem})
            if not candidatos:
                if servidos == 0:
                    return {"factible": False, "regla": regla,
                            "diagnostico": "ninguna tarea pendiente cabe en un viaje vacío"}
                break
            menor = min(c["acceso_m"] for c in candidatos)
            cercanos = [c for c in candidatos if abs(c["acceso_m"] - menor) <= TOLERANCIA]
            elegido = min(cercanos, key=lambda c: clave_desempate(regla, c, carga, capacidad))
            a_serv = arcos[elegido["indice_arco"]]
            for i in reconstruir(posicion, a_serv["de"], ant[v][posicion], arcos):
                mover(i, "transito", carga, 0.0)
            carga += elegido["demanda_kg"]
            mover(elegido["indice_arco"], "servicio", carga, elegido["demanda_kg"])
            posicion = a_serv["a"]
            pendientes.remove(elegido["segmento"])
            servidos += 1
        for i in reconstruir(posicion, ETQ, ant[v][posicion], arcos):
            mover(i, "transito", carga, 0.0)
        mv = movimientos[inicio:]
        viajes.append({"viaje": n_viaje, "tareas": servidos, "carga_kg": round(carga, 3),
                       "distancia_m": round(sum(m["costo_m"] for m in mv), 3)})
        n_viaje += 1
    return {"factible": True, "regla": regla, "movimientos": movimientos, "viajes": viajes}


def revisar(res, arcos, tareas, opciones, col, capacidad):
    por_id = {a["id"]: a for a in arcos}
    servicios, dem_obs = defaultdict(int), 0.0
    por_viaje = defaultdict(list)
    ok = dict(arcos_existentes=True, sentido_permitido=True, capacidad=True)
    validas = {s: {arcos[i]["id"] for i in idx} for s, idx in opciones.items()}
    for m in res["movimientos"]:
        por_viaje[m["viaje"]].append(m)
        if m["arco_id"] not in por_id:
            ok["arcos_existentes"] = False
            continue
        if m["modo"] == "servicio":
            servicios[m["segmento"]] += 1
            dem_obs += m["demanda_agregada_kg"]
            if m["arco_id"] not in validas.get(m["segmento"], set()):
                ok["sentido_permitido"] = False
        if m["carga_despues_kg"] > capacidad + TOLERANCIA:
            ok["capacidad"] = False
    ok.update(continuidad=True, extremos_en_etq=True, etq_solo_en_extremos=True,
              recalculo_carga=True)
    for v, sec in por_viaje.items():
        if sec[0]["de"] != ETQ or sec[-1]["a"] != ETQ:
            ok["extremos_en_etq"] = False
        if any(m["de"] == ETQ for m in sec[1:]) or any(m["a"] == ETQ for m in sec[:-1]):
            ok["etq_solo_en_extremos"] = False
        carga = 0.0
        for p, m in enumerate(sec):
            if p > 0 and sec[p - 1]["a"] != m["de"]:
                ok["continuidad"] = False
            if m["modo"] == "servicio":
                carga += m["demanda_agregada_kg"]
            if abs(carga - m["carga_despues_kg"]) > 1e-5:
                ok["recalculo_carga"] = False
    ok["cobertura_exacta"] = set(servicios) == set(tareas) and all(
        servicios[s] == 1 for s in tareas)
    esperada = sum(t[col] for t in tareas.values())
    ok["demanda_total"] = abs(dem_obs - esperada) <= 1e-4
    recalculada = sum(costo_arco(por_id[m["arco_id"]], m["viaje"]) for m in res["movimientos"])
    ok["distancia_con_costo_modelo"] = abs(recalculada - sum(m["costo_m"] for m in res["movimientos"])) <= 1e-4
    return ok


def main():
    ruta_inst, salida, refs = sys.argv[1], sys.argv[2], sys.argv[3:]
    inst, arcos, adyacencia, tareas, opciones, nodos = cargar(ruta_inst)
    optimo = {}
    for r in refs:
        d = json.load(open(r, encoding="utf-8"))
        if d["highs"]["estado"] == "Optimal":
            optimo[d["corrida"]] = (d["highs"]["objetivo_m"], d["K"], r.split("/")[-1])
    print("referencias HiGHS:", {k: (round(v[0], 1), v[1]) for k, v in sorted(optimo.items())})

    t0 = time.perf_counter()
    dist, ant = {1: {}, 2: {}}, {1: {}, 2: {}}
    for v in (1, 2):
        for o in sorted(nodos):
            dist[v][o], ant[v][o] = dijkstra(o, arcos, adyacencia, nodos, v)
    t_dijkstra = time.perf_counter() - t0
    print(f"Dijkstra desde {len(nodos)} nodos, 2 costos: {t_dijkstra:.2f} s", flush=True)

    filas = []
    for n, corrida in enumerate(inst["corridas"], start=1):
        col, cap = corrida["horizonte"], corrida["capacidad_kg"]
        for regla in REGLAS:
            t1 = time.perf_counter()
            res = construir(arcos, tareas, opciones, col, cap, regla, dist, ant)
            seg = time.perf_counter() - t1
            fila = {"corrida": n, "horizonte": col, "capacidad_kg": cap, "regla": regla,
                    "segundos_construccion": round(seg, 3)}
            if not res["factible"]:
                fila["factible"] = False
                fila["diagnostico"] = res["diagnostico"]
                filas.append(fila)
                print(n, regla, "NO FACTIBLE:", res["diagnostico"])
                continue
            rev = revisar(res, arcos, tareas, opciones, col, cap)
            mv = res["movimientos"]
            total = sum(m["costo_m"] for m in mv)
            en_sector = [m for m in mv if m["rol"] not in ("etq_ida", "etq_vuelta")]
            fila.update(
                factible=all(rev.values()), revisiones=rev, viajes=len(res["viajes"]),
                detalle_viajes=res["viajes"], total_m=round(total, 3),
                etq_m=round(sum(m["costo_m"] for m in mv if m["rol"] in ("etq_ida", "etq_vuelta")), 3),
                sector_m=round(sum(m["costo_m"] for m in en_sector), 3),
                recolectando_m=round(sum(m["costo_m"] for m in en_sector if m["modo"] == "servicio"), 3),
                sin_recoger_sector_m=round(sum(m["costo_m"] for m in en_sector if m["modo"] == "transito"), 3),
                movimientos=[[m["viaje"], m["arco_id"], m["modo"]] for m in mv])
            if n in optimo:
                opt, K, archivo = optimo[n]
                fila.update(optimo_highs_m=round(opt, 3), K_highs=K, referencia=archivo,
                            sobre_optimo_m=round(total - opt, 3),
                            sobre_optimo_pct=round(100 * (total - opt) / opt, 2))
            filas.append(fila)
            fallas = [k for k, ok in rev.items() if not ok]
            print(f"corrida {n} ({col}, {cap:.0f} kg) | {regla:16s} | viajes {fila['viajes']} | "
                  f"total {total:10.1f} m | sector {fila['sector_m']:9.1f} | sin recoger "
                  f"{fila['sin_recoger_sector_m']:8.1f} | óptimo {fila.get('optimo_highs_m', '-')} | "
                  f"+{fila.get('sobre_optimo_pct', '-')} % | {seg:.2f} s | revisiones: "
                  f"{'todas bien' if not fallas else fallas}", flush=True)

    json.dump({"instancia": ruta_inst, "segundos_dijkstra": round(t_dijkstra, 3),
               "filas": filas}, open(salida, "w", encoding="utf-8"), ensure_ascii=False)
    print("guardado:", salida)


if __name__ == "__main__":
    main()
