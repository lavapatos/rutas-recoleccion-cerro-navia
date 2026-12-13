"""Recorrido mínimo que cubre las calles con trazo del croquis A-6 (sección VI-C del informe).

Uso, desde esta carpeta:
  python -u cartero_rural.py ../datos/instancia_croquis.json resultado_cartero.json [--tiempo S] [--solo_armar]

Modelo (problema del cartero rural en grafo mixto, un vehículo, inicio y fin libres):
  x_a >= 0 entera   veces que el camión pasa por el arco a (arco = pieza de calle en un sentido permitido)
  s_v, e_v binarias el recorrido empieza (s) o termina (e) en el nodo v
  g_a >= 0          flujo de conexión por el arco a
  min  sum_a largo_a * x_a
  R1  sum_v s_v = 1 y sum_v e_v = 1
  R2  para cada nodo v: sum_{a sale de v} x_a - sum_{a entra a v} x_a - s_v + e_v = 0
  R3  para cada calle obligatoria g: sum_{a en g} x_a >= 1
  R4  g_a - N * x_a <= 0                     (solo hay flujo por arcos recorridos)
  R5  para cada nodo v: sum_{entra} g - sum_{sale} g + N * s_v = d_v
      d_v = 1 si v es el nodo "de" del primer arco de alguna calle obligatoria (terminal), 0 si no; N = número
      de terminales. El inicio entrega N unidades y cada terminal recibe 1: todo terminal queda unido al
      inicio por arcos recorridos, y con R2 el recorrido es continuo.
Salida: estado, metros, inicio, fin, arcos usados con sus veces, y comprobaciones de R1 a R3 y de conexión.
"""
import argparse
import collections
import json
import time


def armar(ins):
    arcos, grupos = ins["arcos"], ins["grupos"]
    nodos = ins["nodos"]
    iv = {v: i for i, v in enumerate(nodos)}
    nA, nV = len(arcos), len(nodos)
    X, S, E, G = 0, nA, nA + nV, nA + 2 * nV          # bloques de columnas
    ncol = nA + 2 * nV + nA
    term = sorted({arcos[g["arcos"][0]]["de"] for g in grupos})
    N = len(term)
    costo = [a["largo_m"] for a in arcos] + [0.0] * (2 * nV + nA)
    inf = 1e30
    inferior = [0.0] * ncol
    superior = [inf] * nA + [1.0] * (2 * nV) + [inf] * nA
    entera = [True] * nA + [True] * (2 * nV) + [False] * nA
    filas = []  # (indices, valores, fila_inf, fila_sup, tipo)
    filas.append(([S + i for i in range(nV)], [1.0] * nV, 1.0, 1.0, "R1"))
    filas.append(([E + i for i in range(nV)], [1.0] * nV, 1.0, 1.0, "R1"))
    sale = collections.defaultdict(list)
    entra = collections.defaultdict(list)
    for k, a in enumerate(arcos):
        sale[a["de"]].append(k)
        entra[a["a"]].append(k)
    for v in nodos:
        i = iv[v]
        idx = [X + k for k in sale[v]] + [X + k for k in entra[v]] + [S + i, E + i]
        val = [1.0] * len(sale[v]) + [-1.0] * len(entra[v]) + [-1.0, 1.0]
        filas.append((idx, val, 0.0, 0.0, "R2"))
    for g in grupos:
        filas.append(([X + k for k in g["arcos"]], [1.0] * len(g["arcos"]), 1.0, inf, "R3"))
    for k in range(nA):
        filas.append(([G + k, X + k], [1.0, -float(N)], -inf, 0.0, "R4"))
    ts = set(term)
    for v in nodos:
        i = iv[v]
        d = 1.0 if v in ts else 0.0
        idx = [G + k for k in entra[v]] + [G + k for k in sale[v]] + [S + i]
        val = [1.0] * len(entra[v]) + [-1.0] * len(sale[v]) + [float(N)]
        filas.append((idx, val, d, d, "R5"))
    ini, idx, val, finf, fsup = [0], [], [], [], []
    for f in filas:
        idx += f[0]
        val += f[1]
        ini.append(len(idx))
        finf.append(f[2])
        fsup.append(f[3])
    tipos = collections.Counter(f[4] for f in filas)
    return {"n_col": ncol, "costo": costo, "inferior": inferior, "superior": superior, "entera": entera,
            "ini": ini, "idx": idx, "val": val, "finf": finf, "fsup": fsup,
            "bloques": {"X": X, "S": S, "E": E, "G": G}, "nA": nA, "nV": nV, "N": N, "tipos": dict(tipos)}


def resolver(m, tiempo, ruta_log):
    import highspy
    h = highspy.Highs()
    h.setOptionValue("time_limit", float(tiempo))
    h.setOptionValue("log_file", ruta_log)
    lp = highspy.HighsLp()
    lp.num_col_ = m["n_col"]
    lp.num_row_ = len(m["finf"])
    lp.col_cost_ = m["costo"]
    lp.col_lower_ = m["inferior"]
    lp.col_upper_ = m["superior"]
    lp.row_lower_ = m["finf"]
    lp.row_upper_ = m["fsup"]
    lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
    lp.a_matrix_.start_ = m["ini"]
    lp.a_matrix_.index_ = m["idx"]
    lp.a_matrix_.value_ = m["val"]
    lp.integrality_ = [highspy.HighsVarType.kInteger if e else highspy.HighsVarType.kContinuous for e in m["entera"]]
    h.passModel(lp)
    t0 = time.time()
    h.run()
    info = h.getInfo()
    res = {"estado": h.modelStatusToString(h.getModelStatus()), "segundos": round(time.time() - t0, 2),
           "objetivo_m": info.objective_function_value, "cota_inferior_m": info.mip_dual_bound,
           "brecha": info.mip_gap, "nodos_bb": info.mip_node_count}
    valores = list(h.getSolution().col_value) if info.primal_solution_status == 2 else None
    return res, valores


def revisar(ins, m, valores):
    arcos, grupos, nodos = ins["arcos"], ins["grupos"], ins["nodos"]
    X, S, E = m["bloques"]["X"], m["bloques"]["S"], m["bloques"]["E"]
    x = [round(valores[X + k]) for k in range(m["nA"])]
    inicio = [nodos[i] for i in range(m["nV"]) if round(valores[S + i]) == 1]
    fin = [nodos[i] for i in range(m["nV"]) if round(valores[E + i]) == 1]
    bal = collections.Counter()
    for k, a in enumerate(arcos):
        bal[a["de"]] += x[k]
        bal[a["a"]] -= x[k]
    for v in inicio:
        bal[v] -= 1
    for v in fin:
        bal[v] += 1
    sin_cubrir = [g["tramo"] for g in grupos if sum(x[k] for k in g["arcos"]) < 1]
    # conexión: nodos alcanzables desde el inicio por arcos usados
    ady = collections.defaultdict(list)
    for k, a in enumerate(arcos):
        if x[k] > 0:
            ady[a["de"]].append(a["a"])
    vistos, pila = set(inicio), list(inicio)
    while pila:
        v = pila.pop()
        for w in ady[v]:
            if w not in vistos:
                vistos.add(w)
                pila.append(w)
    no_alcanzados = [g["tramo"] for g in grupos if arcos[g["arcos"][0]]["de"] not in vistos and arcos[g["arcos"][0]]["a"] not in vistos]
    total = sum(arcos[k]["largo_m"] * x[k] for k in range(m["nA"]))
    req = sum(g["largo_m"] for g in grupos)
    usados = [{"arco": k, "de": arcos[k]["de"], "a": arcos[k]["a"], "nombre": arcos[k]["nombre"],
               "largo_m": arcos[k]["largo_m"], "veces": x[k]} for k in range(m["nA"]) if x[k] > 0]
    return {"inicio": inicio, "fin": fin, "metros_total": round(total, 1), "metros_calles_obligatorias": round(req, 1),
            "metros_extra": round(total - req, 1), "nodos_sin_balance": sum(1 for v in bal.values() if v != 0),
            "calles_sin_cubrir": sin_cubrir, "calles_no_alcanzadas_desde_inicio": no_alcanzados,
            "arcos_usados": usados}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("instancia")
    p.add_argument("salida")
    p.add_argument("--tiempo", type=float, default=600)
    p.add_argument("--solo_armar", action="store_true")
    a = p.parse_args()
    ins = json.load(open(a.instancia, encoding="utf-8"))
    m = armar(ins)
    print("columnas:", m["n_col"], "| filas:", len(m["finf"]), "| por tipo:", m["tipos"], "| terminales N:", m["N"],
          "| no ceros:", len(m["idx"]), flush=True)
    if a.solo_armar:
        return
    res, valores = resolver(m, a.tiempo, a.salida.replace(".json", "_highs.log"))
    print("HiGHS:", res, flush=True)
    salida = {"highs": res}
    if valores is not None:
        rev = revisar(ins, m, valores)
        salida.update(rev)
        print({k: v for k, v in rev.items() if k != "arcos_usados"}, flush=True)
    json.dump(salida, open(a.salida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("guardado:", a.salida, flush=True)


if __name__ == "__main__":
    main()
