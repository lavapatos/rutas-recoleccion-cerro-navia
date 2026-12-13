"""Modelo de flujo de carga para el sector A 03 de Cerro Navia, resuelto con HiGHS.

Adapta las ecuaciones (25) a (34) de Benavent, Corberán, Gouveia, Mourão y Pinto (2013).
Conjuntos, parámetros, variables x, y, f, objetivo y restricciones R1 a R9: sección V-C del
informe (informe/informe_final.pdf).

Uso, desde esta carpeta:
  python modelo_flujo_carga.py ../datos/instancia_A03.json resultados_30min/ [--corrida N] [--tiempo 1800] [--solo_tamano]

  --corrida N     corre solo la corrida N (1 a 6, en el orden de la instancia). Sin ella corre todas.
  --tiempo S      límite de tiempo de HiGHS por resolución, en segundos (por defecto 1800).
  --solo_tamano   arma el modelo e imprime su tamaño sin llamar a HiGHS.

Regla de K: parte en K_inicial de la instancia. Si HiGHS informa "Infeasible", sube en 1,
hasta K_inicial + 2.
"""
import argparse
import collections
import json
import os
import time

import networkx as nx
import numpy as np


def armar(inst, corrida, K):
    etq = inst["etq"]
    nodos = inst["nodos"]
    arcos = inst["arcos"]
    tareas = inst["tareas"]
    capacidad = corrida["capacidad_kg"]
    horizonte = corrida["horizonte"]

    id_arco = {a["id"]: i for i, a in enumerate(arcos)}
    largo = np.array([a["largo_m"] for a in arcos])
    arcos_ida = [i for i, a in enumerate(arcos) if a["rol"] == "etq_ida"]
    arcos_servicio = []
    basura_arco = {}
    arcos_de_tarea = []
    for t in tareas:
        ids = [id_arco[x] for x in t["arcos"]]
        arcos_de_tarea.append(ids)
        for i in ids:
            arcos_servicio.append(i)
            basura_arco[i] = t[horizonte]
    pos_servicio = {a: j for j, a in enumerate(arcos_servicio)}
    entran = collections.defaultdict(list)
    salen = collections.defaultdict(list)
    for i, a in enumerate(arcos):
        salen[a["de"]].append(i)
        entran[a["a"]].append(i)

    nA, nR = len(arcos), len(arcos_servicio)
    por_viaje = nR + 2 * nA

    def x(k, a):
        return k * por_viaje + pos_servicio[a]

    def y(k, a):
        return k * por_viaje + nR + a

    def f(k, a):
        return k * por_viaje + nR + nA + a

    n_col = K * por_viaje
    costo = np.zeros(n_col)
    inferior = np.zeros(n_col)
    superior = np.full(n_col, np.inf)
    entera = np.zeros(n_col, dtype=bool)
    for k in range(K):
        for a in range(nA):
            c = 0.0 if (k == 0 and a in set_ida(arcos_ida)) else largo[a]
            costo[y(k, a)] = c
            entera[y(k, a)] = True
            if a in pos_servicio:
                costo[x(k, a)] = c
                superior[x(k, a)] = 1.0
                entera[x(k, a)] = True

    filas_ini, filas_idx, filas_val, fila_inf, fila_sup, fila_tipo = [0], [], [], [], [], []

    def fila(coefs, li, ls, tipo):
        for col, v in coefs:
            filas_idx.append(col)
            filas_val.append(v)
        filas_ini.append(len(filas_idx))
        fila_inf.append(li)
        fila_sup.append(ls)
        fila_tipo.append(tipo)

    for k in range(K):
        # R1 continuidad
        for n in nodos:
            coefs = []
            for a in entran[n]:
                coefs.append((y(k, a), 1.0))
                if a in pos_servicio:
                    coefs.append((x(k, a), 1.0))
            for a in salen[n]:
                coefs.append((y(k, a), -1.0))
                if a in pos_servicio:
                    coefs.append((x(k, a), -1.0))
            fila(coefs, 0.0, 0.0, "R1")
    # R2 y R3: cada tarea una vez
    for t, ids in zip(tareas, arcos_de_tarea):
        fila([(x(k, a), 1.0) for k in range(K) for a in ids], 1.0, 1.0, "R2" if t["tipo"] == "A_M" else "R3")
    for k in range(K):
        # R4 una salida desde la ETQ
        fila([(y(k, a), 1.0) for a in arcos_ida], -np.inf, 1.0, "R4")
        # R5 carga que sale de la ETQ
        fila([(f(k, a), 1.0) for a in arcos_ida] + [(x(k, a), -basura_arco[a]) for a in arcos_servicio], 0.0, 0.0, "R5")
        # R6 capacidad
        fila([(x(k, a), basura_arco[a]) for a in arcos_servicio], -np.inf, capacidad, "R6")
        # R7 descuento del contador en cada esquina
        for n in nodos:
            if n == etq:
                continue
            coefs = [(f(k, a), 1.0) for a in entran[n]] + [(f(k, a), -1.0) for a in salen[n]]
            coefs += [(x(k, a), -basura_arco[a]) for a in entran[n] if a in pos_servicio]
            fila(coefs, 0.0, 0.0, "R7")
        # R8 el contador solo viaja por donde pasa el camión
        for a in range(nA):
            coefs = [(f(k, a), 1.0), (y(k, a), -capacidad)]
            if a in pos_servicio:
                coefs.append((x(k, a), -capacidad))
            fila(coefs, -np.inf, 0.0, "R8")

    modelo = {"n_col": n_col, "costo": costo, "inferior": inferior, "superior": superior, "entera": entera,
              "ini": np.array(filas_ini, dtype=np.int32), "idx": np.array(filas_idx, dtype=np.int32),
              "val": np.array(filas_val), "finf": np.array(fila_inf), "fsup": np.array(fila_sup)}
    tam = {"K": K, "variables": n_col, "x": K * nR, "y": K * nA, "f": K * nA,
           "enteras": int(entera.sum()), "restricciones": len(fila_inf),
           "por_tipo": dict(collections.Counter(fila_tipo)), "no_ceros": len(filas_idx)}
    datos = {"arcos": arcos, "largo": largo, "arcos_servicio": arcos_servicio, "basura_arco": basura_arco,
             "arcos_de_tarea": arcos_de_tarea, "x": x, "y": y, "nA": nA, "etq": etq,
             "arcos_ida": arcos_ida, "capacidad": capacidad, "tareas": tareas}
    return modelo, tam, datos


_cache_ida = {}


def set_ida(lista):
    clave = id(lista)
    if clave not in _cache_ida:
        _cache_ida[clave] = set(lista)
    return _cache_ida[clave]


def resolver(modelo, tiempo, ruta_log):
    import highspy
    h = highspy.Highs()
    h.setOptionValue("time_limit", float(tiempo))
    h.setOptionValue("log_file", ruta_log)
    lp = highspy.HighsLp()
    lp.num_col_ = modelo["n_col"]
    lp.num_row_ = len(modelo["finf"])
    lp.col_cost_ = modelo["costo"]
    lp.col_lower_ = modelo["inferior"]
    lp.col_upper_ = modelo["superior"]
    lp.row_lower_ = modelo["finf"]
    lp.row_upper_ = modelo["fsup"]
    lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
    lp.a_matrix_.start_ = modelo["ini"]
    lp.a_matrix_.index_ = modelo["idx"]
    lp.a_matrix_.value_ = modelo["val"]
    lp.integrality_ = [highspy.HighsVarType.kInteger if e else highspy.HighsVarType.kContinuous
                       for e in modelo["entera"]]
    h.passModel(lp)
    t0 = time.time()
    h.run()
    seg = time.time() - t0
    estado = h.modelStatusToString(h.getModelStatus())
    info = h.getInfo()
    res = {"estado": estado, "segundos": round(seg, 2),
           "objetivo_m": info.objective_function_value, "cota_inferior_m": info.mip_dual_bound,
           "brecha": info.mip_gap, "nodos_bb": info.mip_node_count}
    valores = None
    if info.primal_solution_status == 2:  # 2 = solución factible disponible
        valores = np.array(h.getSolution().col_value)
    return res, valores


def revisar(datos, valores, K):
    arcos, largo = datos["arcos"], datos["largo"]
    x, y, etq = datos["x"], datos["y"], datos["etq"]
    viajes, problemas = [], []
    veces_tarea = [0] * len(datos["tareas"])
    for k in range(K):
        uso = {}
        kg = 0.0
        m = collections.Counter()
        for a in range(datos["nA"]):
            ny = int(round(valores[y(k, a)]))
            nx_ = int(round(valores[x(k, a)])) if a in datos["basura_arco"] else 0
            if ny + nx_ == 0:
                continue
            uso[a] = ny + nx_
            rol = arcos[a]["rol"]
            if nx_:
                m["recolectando"] += largo[a]
                kg += datos["basura_arco"][a]
            if ny:
                clave = {"etq_ida": "ida_etq", "etq_vuelta": "vuelta_etq"}.get(rol, "sin_recolectar")
                m[clave] += ny * largo[a]
        for j, ids in enumerate(datos["arcos_de_tarea"]):
            veces_tarea[j] += sum(int(round(valores[x(k, a)])) for a in ids)
        if not uso:
            viajes.append({"viaje": k + 1, "usado": False})
            continue
        G = nx.MultiDiGraph()
        for a, n in uso.items():
            for _ in range(n):
                G.add_edge(arcos[a]["de"], arcos[a]["a"], arco=arcos[a]["id"])
        balance = all(G.in_degree(v) == G.out_degree(v) for v in G.nodes())
        conexo = nx.is_weakly_connected(G) and etq in G
        sec = []
        if balance and conexo:
            sec = [G.edges[u, v, kk]["arco"] for u, v, kk in nx.eulerian_circuit(G, source=etq, keys=True)]
        if not balance:
            problemas.append(f"viaje {k + 1}: entradas distintas de salidas")
        if not conexo:
            problemas.append(f"viaje {k + 1}: arcos usados no conectados con la ETQ")
        if kg > datos["capacidad"] + 1e-6:
            problemas.append(f"viaje {k + 1}: carga {kg} mayor que la capacidad")
        viajes.append({"viaje": k + 1, "usado": True, "kg": round(kg, 1),
                       "m_recolectando": round(m["recolectando"], 1),
                       "m_sin_recolectar": round(m["sin_recolectar"], 1),
                       "m_ida_etq_real": round(m["ida_etq"], 1),
                       "m_ida_etq_contada": 0.0 if k == 0 else round(m["ida_etq"], 1),
                       "m_vuelta_etq": round(m["vuelta_etq"], 1),
                       "entradas_igual_salidas": balance, "conectado_con_etq": conexo,
                       "arcos_en_secuencia": len(sec), "secuencia": sec})
    malas = [datos["tareas"][j]["segmento"] for j, v in enumerate(veces_tarea) if v != 1]
    if malas:
        problemas.append(f"tareas no recolectadas exactamente una vez: {len(malas)}")
    return viajes, problemas, len(malas)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("instancia")
    p.add_argument("carpeta")
    p.add_argument("--corrida", type=int)
    p.add_argument("--tiempo", type=float, default=1800.0)
    p.add_argument("--solo_tamano", action="store_true")
    arg = p.parse_args()
    os.makedirs(arg.carpeta, exist_ok=True)
    inst = json.load(open(arg.instancia, encoding="utf-8"))
    lista = list(enumerate(inst["corridas"], 1))
    if arg.corrida:
        lista = [lista[arg.corrida - 1]]
    for n, corrida in lista:
        K = corrida["K_inicial"]
        while K <= corrida["K_inicial"] + 2:
            nombre = f"corrida{n}_{corrida['horizonte']}_{int(corrida['capacidad_kg'])}kg_K{K}"
            modelo, tam, datos = armar(inst, corrida, K)
            print("==", nombre, "| tamaño:", json.dumps(tam, ensure_ascii=False))
            if arg.solo_tamano:
                break
            res, valores = resolver(modelo, arg.tiempo, os.path.join(arg.carpeta, nombre + "_highs.log"))
            print("   HiGHS:", json.dumps(res, ensure_ascii=False))
            salida = {"corrida": n, **corrida, "K": K, "tamano": tam, "highs": res}
            if valores is not None:
                viajes, problemas, n_malas = revisar(datos, valores, K)
                salida.update(viajes=viajes, problemas=problemas)
                for v in viajes:
                    print("   viaje:", json.dumps({k: v[k] for k in v if k != "secuencia"}, ensure_ascii=False))
                print("   problemas en la revisión:", problemas if problemas else "ninguno")
            json.dump(salida, open(os.path.join(arg.carpeta, nombre + ".json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            if res["estado"] == "Infeasible":
                K += 1
                continue
            break


if __name__ == "__main__":
    main()
