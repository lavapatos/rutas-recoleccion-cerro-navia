"""Por qué R10 sube la cota: compara la relajación lineal con y sin R10.

HiGHS calcula su cota inferior resolviendo el modelo con las variables enteras como continuas
(relajación lineal). Este script resuelve esa relajación para cada corrida con K = 2, sin R10 y con
R10, y muestra por viaje:
  - suma de y en arcos de ida (veces que sale de la ETQ) y en arcos de vuelta (veces que vuelve);
  - metros que la relajación paga en cada parte: recolectando (x), sin recolectar (y en calles),
    ida desde la ETQ y vuelta a la ETQ.
Importa armar() de modelo_flujo_carga.py y agregar_r10() de modelo_con_r10.py, sin cambiarlos.

Uso, desde esta carpeta (necesita highspy):
  python relajacion_r10.py ../datos/instancia_A03.json resultados_30min/ relajacion_r10.json
  Usa las corridas de resultados_30min/ con K = 2.
"""
import glob
import json
import os
import sys
import time

import numpy as np

from modelo_flujo_carga import armar
from modelo_con_r10 import agregar_r10


def resolver_lp(modelo):
    import highspy
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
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
    # sin integrality_: todas las variables continuas (relajación lineal)
    h.passModel(lp)
    t0 = time.time()
    h.run()
    seg = time.time() - t0
    estado = h.modelStatusToString(h.getModelStatus())
    valores = np.array(h.getSolution().col_value)
    return estado, round(seg, 2), valores


def desglose(inst, datos, valores, K):
    arcos = inst["arcos"]
    x, y, largo = datos["x"], datos["y"], datos["largo"]
    viajes = []
    for k in range(K):
        d = {"viaje": k + 1, "salidas_etq": 0.0, "vueltas_etq": 0.0, "m_recolectando": 0.0,
             "m_sin_recolectar": 0.0, "m_ida_etq_pagada": 0.0, "m_vuelta_etq": 0.0, "kg": 0.0}
        for a in range(datos["nA"]):
            rol = arcos[a]["rol"]
            vy = valores[y(k, a)]
            if rol == "etq_ida":
                d["salidas_etq"] += vy
                if k > 0:
                    d["m_ida_etq_pagada"] += vy * largo[a]
            elif rol == "etq_vuelta":
                d["vueltas_etq"] += vy
                d["m_vuelta_etq"] += vy * largo[a]
            else:
                d["m_sin_recolectar"] += vy * largo[a]
            if a in datos["basura_arco"]:
                vx = valores[x(k, a)]
                d["m_recolectando"] += vx * largo[a]
                d["kg"] += vx * datos["basura_arco"][a]
        viajes.append({c: round(v, 3) if isinstance(v, float) else v for c, v in d.items()})
    return viajes


def main():
    inst = json.load(open(sys.argv[1], encoding="utf-8"))
    previos = []
    for ruta in sorted(glob.glob(os.path.join(sys.argv[2], "corrida*.json"))):
        d = json.load(open(ruta, encoding="utf-8"))
        if d["K"] == 2:
            previos.append(d)
    salida = []
    for d in previos:
        n, K = d["corrida"], d["K"]
        corrida = inst["corridas"][n - 1]
        for con_r10 in (False, True):
            modelo, tam, datos = armar(inst, corrida, K)
            n_ref = agregar_r10(modelo, datos, inst, corrida, K) if con_r10 else 0
            estado, seg, valores = resolver_lp(modelo)
            obj = float(modelo["costo"] @ valores)
            viajes = desglose(inst, datos, valores, K)
            fila = {"corrida": n, "horizonte": corrida["horizonte"], "capacidad_kg": corrida["capacidad_kg"],
                    "R10": con_r10, "filas_R10": n_ref, "estado": estado, "segundos": seg,
                    "objetivo_relajacion_m": round(obj, 1), "viajes": viajes}
            salida.append(fila)
            print(f"== corrida {n} ({corrida['horizonte']}, {int(corrida['capacidad_kg'])} kg) | R10: {con_r10}"
                  f" | {estado} en {seg} s | objetivo de la relajación: {round(obj, 1)} m", flush=True)
            for v in viajes:
                print("   viaje:", json.dumps(v, ensure_ascii=False), flush=True)
    json.dump(salida, open(sys.argv[3], "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
