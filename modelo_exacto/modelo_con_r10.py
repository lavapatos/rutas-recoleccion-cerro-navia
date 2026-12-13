"""Corridas con solución inicial y con la restricción R10, uso obligatorio de cada viaje.

Importa armar() y revisar() de modelo_flujo_carga.py, sin cambiarlos, y agrega:
  - solución inicial: la ruta guardada por modelo_flujo_carga.py en una corrida anterior. La secuencia
    guardada lista arcos sin decir si se recolecta. Cada tarea se asigna al viaje donde aparece un
    arco suyo. Si aparece en los dos, se asigna al viaje con más capacidad libre, sin pasar la
    capacidad. x = 1 en ese arco, y = veces que el viaje pasa por el arco menos x. f se calcula
    recorriendo la secuencia: en cada pasada f suma la basura que falta recoger, y baja al recoger.
    A HiGHS se le entregan solo x e y (las enteras), como indica la guía de HiGHS ("Further features").
  - R10: si la demanda supera (K - 1) x capacidad, ninguna solución entera deja un viaje sin
    usar (R6). Cada viaje usado sale una vez de la ETQ (R4) y vuelve una vez (R1 en la ETQ). Se agrega,
    por viaje: suma de y en arcos de ida = 1 y suma de y en arcos de vuelta = 1.

Uso, desde esta carpeta:
  python modelo_con_r10.py ../datos/instancia_A03.json resultados_30min/ resultados_optimos/
         [--corrida N] [--tiempo 3600] [--sin_inicio] [--sin_r10] [--solo_revisar]
  Corre las corridas de resultados_30min/ cuyo estado no es "Optimal", con el mismo K.
  --solo_revisar  no llama a HiGHS. Arma la solución inicial y comprueba en Python que cumple todas
                  las filas, cotas e integralidad del modelo (con R10 si corresponde).
Escribe <nombre>.json y <nombre>_highs.log por corrida, e imprime la hora de inicio y término.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import time

import numpy as np

from modelo_flujo_carga import armar, revisar


def ahora():
    return datetime.datetime.now().isoformat(timespec="seconds")


def agregar_r10(modelo, datos, inst, corrida, K):
    if not corrida["demanda_total_kg"] > (K - 1) * corrida["capacidad_kg"]:
        return 0
    arcos = inst["arcos"]
    ida = [i for i, a in enumerate(arcos) if a["rol"] == "etq_ida"]
    vuelta = [i for i, a in enumerate(arcos) if a["rol"] == "etq_vuelta"]
    y = datos["y"]
    ini, idx, val = list(modelo["ini"]), list(modelo["idx"]), list(modelo["val"])
    finf, fsup = list(modelo["finf"]), list(modelo["fsup"])
    for k in range(K):
        for grupo in (ida, vuelta):
            for a in grupo:
                idx.append(y(k, a))
                val.append(1.0)
            ini.append(len(idx))
            finf.append(1.0)
            fsup.append(1.0)
    modelo["ini"] = np.array(ini, dtype=np.int32)
    modelo["idx"] = np.array(idx, dtype=np.int32)
    modelo["val"] = np.array(val)
    modelo["finf"] = np.array(finf)
    modelo["fsup"] = np.array(fsup)
    return 2 * K


def solucion_inicial(inst, datos, modelo, previo, K):
    id_arco = {a["id"]: i for i, a in enumerate(inst["arcos"])}
    x, y, nA = datos["x"], datos["y"], datos["nA"]
    q, W = datos["basura_arco"], datos["capacidad"]
    secuencias = [[id_arco[s] for s in v.get("secuencia", [])] for v in previo["viajes"]]
    secuencias += [[] for _ in range(K - len(secuencias))]
    cuenta = [collections.Counter(s) for s in secuencias]
    carga = [0.0] * K
    elegido, dudosas = {}, []
    for j, ids in enumerate(datos["arcos_de_tarea"]):
        opciones = [(k, a) for k in range(K) for a in ids if cuenta[k][a] > 0]
        viajes = sorted({k for k, _ in opciones})
        if not viajes:
            raise SystemExit(f"la tarea {j} no aparece en la ruta guardada")
        if len(viajes) == 1:
            k = viajes[0]
            a = next(a for kk, a in opciones if kk == k)
            elegido[j] = (k, a)
            carga[k] += q[a]
        else:
            dudosas.append((j, opciones))
    for j, opciones in dudosas:
        viajes = sorted({k for k, _ in opciones})
        k = max(viajes, key=lambda kk: W - carga[kk])
        a = next(a for kk, a in opciones if kk == k)
        if carga[k] + q[a] > W + 1e-6:
            raise SystemExit(f"la tarea {j} no cabe en ningún viaje donde aparece")
        elegido[j] = (k, a)
        carga[k] += q[a]
    v = np.zeros(modelo["n_col"])
    servidos = [set() for _ in range(K)]
    for j, (k, a) in elegido.items():
        v[x(k, a)] = 1.0
        servidos[k].add(a)
    for k in range(K):
        for a, c in cuenta[k].items():
            v[y(k, a)] = c - (1 if a in servidos[k] else 0)
        falta = carga[k]
        pendiente = set(servidos[k])
        for a in secuencias[k]:
            v[y(k, a) + nA] += falta  # f(k, a) = y(k, a) + nA, igual que en armar()
            if a in pendiente:
                falta -= q[a]
                pendiente.discard(a)
    info = {"tareas_en_un_viaje": len(elegido) - len(dudosas), "tareas_en_dos_viajes": len(dudosas),
            "kg_por_viaje": [round(c, 1) for c in carga]}
    return v, info


def comprobar(modelo, v):
    ini, idx, val = modelo["ini"], modelo["idx"], modelo["val"]
    n_filas = len(modelo["finf"])
    fila_de = np.repeat(np.arange(n_filas), np.diff(ini))
    Ax = np.bincount(fila_de, weights=val * v[idx], minlength=n_filas)
    tol = 1e-6
    ent = modelo["entera"]
    return {"filas": n_filas,
            "filas_no_cumplidas": int(((Ax < modelo["finf"] - tol) | (Ax > modelo["fsup"] + tol)).sum()),
            "cotas_no_cumplidas": int(((v < modelo["inferior"] - tol) | (v > modelo["superior"] + tol)).sum()),
            "enteras_no_enteras": int((np.abs(v[ent] - np.round(v[ent])) > 1e-9).sum()),
            "objetivo_m": round(float(modelo["costo"] @ v), 3)}


def resolver_b(modelo, tiempo, ruta_log, inicio):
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
    estado_inicio = None
    if inicio is not None:
        cols = np.flatnonzero(modelo["entera"]).astype(np.int32)
        estado_inicio = str(h.setSolution(len(cols), cols, inicio[cols].astype(np.float64)))
    t0 = time.time()
    h.run()
    seg = time.time() - t0
    info = h.getInfo()
    res = {"estado": h.modelStatusToString(h.getModelStatus()), "segundos": round(seg, 2),
           "objetivo_m": info.objective_function_value, "cota_inferior_m": info.mip_dual_bound,
           "brecha": info.mip_gap, "nodos_bb": info.mip_node_count, "estado_setSolution": estado_inicio}
    valores = None
    if info.primal_solution_status == 2:  # 2 = solución factible disponible
        valores = np.array(h.getSolution().col_value)
    return res, valores


def main():
    p = argparse.ArgumentParser()
    p.add_argument("instancia")
    p.add_argument("previos")
    p.add_argument("carpeta")
    p.add_argument("--corrida", type=int)
    p.add_argument("--tiempo", type=float, default=3600.0)
    p.add_argument("--sin_inicio", action="store_true")
    p.add_argument("--sin_r10", action="store_true")
    p.add_argument("--solo_revisar", action="store_true")
    arg = p.parse_args()
    inst = json.load(open(arg.instancia, encoding="utf-8"))
    previos = []
    for ruta in sorted(glob.glob(os.path.join(arg.previos, "corrida*.json"))):
        d = json.load(open(ruta, encoding="utf-8"))
        if d["highs"]["estado"] == "Optimal" or (arg.corrida and d["corrida"] != arg.corrida):
            continue
        previos.append(d)
    if not arg.solo_revisar:
        os.makedirs(arg.carpeta, exist_ok=True)
    print("inicio:", ahora(), "| corridas:", [d["corrida"] for d in previos], flush=True)
    for d in previos:
        n, K = d["corrida"], d["K"]
        corrida = inst["corridas"][n - 1]
        if corrida["horizonte"] != d["horizonte"] or corrida["capacidad_kg"] != d["capacidad_kg"]:
            raise SystemExit(f"la corrida {n} guardada no coincide con la instancia")
        modelo, tam, datos = armar(inst, corrida, K)
        n_ref = 0 if arg.sin_r10 else agregar_r10(modelo, datos, inst, corrida, K)
        nombre = (f"corrida{n}_{corrida['horizonte']}_{int(corrida['capacidad_kg'])}kg_K{K}_b"
                  + ("_sininicio" if arg.sin_inicio else "") + ("" if n_ref else "_sinr10"))
        print("==", nombre, "| filas R10 agregadas:", n_ref, "| filas totales:", len(modelo["finf"]), flush=True)
        inicio, chequeo, info_ini = None, None, None
        if not arg.sin_inicio:
            inicio, info_ini = solucion_inicial(inst, datos, modelo, d, K)
            chequeo = comprobar(modelo, inicio)
            print("   solución inicial:", json.dumps(info_ini, ensure_ascii=False), flush=True)
            print("   comprobación:", json.dumps(chequeo, ensure_ascii=False),
                  "| objetivo guardado:", round(d["highs"]["objetivo_m"], 3), flush=True)
        if arg.solo_revisar:
            continue
        print("   comienza HiGHS:", ahora(), flush=True)
        res, valores = resolver_b(modelo, arg.tiempo, os.path.join(arg.carpeta, nombre + "_highs.log"), inicio)
        print("   termina HiGHS:", ahora(), flush=True)
        print("   HiGHS:", json.dumps(res, ensure_ascii=False), flush=True)
        salida = {"corrida": n, **corrida, "K": K, "tamano": tam, "filas_R10": n_ref,
                  "inicio": info_ini, "comprobacion_inicio": chequeo, "highs": res}
        if valores is not None:
            viajes, problemas, _ = revisar(datos, valores, K)
            x, arcos = datos["x"], inst["arcos"]
            for k, v in enumerate(viajes):
                v["recolecta"] = [arcos[a]["id"] for a in datos["arcos_servicio"] if round(valores[x(k, a)]) == 1]
            salida.update(viajes=viajes, problemas=problemas)
            for v in viajes:
                print("   viaje:", json.dumps({c: v[c] for c in v if c not in ("secuencia", "recolecta")},
                                              ensure_ascii=False), flush=True)
            print("   problemas en la revisión:", problemas if problemas else "ninguno", flush=True)
        json.dump(salida, open(os.path.join(arg.carpeta, nombre + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    print("fin:", ahora(), flush=True)


if __name__ == "__main__":
    main()
