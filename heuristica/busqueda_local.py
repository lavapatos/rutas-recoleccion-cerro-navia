"""Búsqueda local sobre la solución de la heurística (heuristica.py).

Movimientos, según Li y otros (arXiv 2507.21740, sección IV-C1a), que los atribuyen a
Tang, Mei y Yao (2009):
  - single insertion: una tarea sale de su posición y entra en otra posición;
  - double insertion: dos tareas consecutivas salen y entran juntas en otra posición;
  - swap: dos tareas intercambian sus posiciones.
Decisiones del equipo:
  - al poner una tarea de doble sentido en una posición se usa el sentido más corto
    (en single insertion y swap). En double insertion el bloque mantiene sus sentidos;
  - no se crean viajes nuevos ni se vacía un viaje (la cantidad de viajes no cambia);
  - mejor mejora: en cada iteración se aplica el movimiento que más acorta, hasta que
    ninguno acorte o se acabe el tiempo límite.
Costo igual que en el modelo exacto y en heuristica.py: caminos más cortos entre tareas, la ETQ
solo en los extremos de cada viaje y la ida del primer viaje en 0.
Revisiones: las mismas de heuristica.py sobre la ruta final completa, más el control de que
cada movimiento cambia el total en exactamente lo calculado.

Uso, desde esta carpeta:
  python busqueda_local.py ../datos/instancia_A03.json resultados/resultado_heuristica.json resultados/resultado_mejora.json
         --referencias ../modelo_exacto/resultados_optimos/*.json [--limite 300] [--todas]
Sin --todas parte solo de la mejor regla de cada corrida.
"""
import argparse
import json
import time

from heuristica import ETQ, cargar, costo_arco, dijkstra, reconstruir, revisar

EPS = 1e-6


def rutas_de(movimientos, arcos, viajes):
    """Lista de tareas de cada viaje, en orden, a partir de los movimientos [viaje, arco_id, modo]."""
    indice_por_id = {a["id"]: i for i, a in enumerate(arcos)}
    rutas = [[] for _ in range(viajes)]
    for viaje, arco_id, modo in movimientos:
        if modo == "servicio":
            i = indice_por_id[arco_id]
            rutas[viaje - 1].append((arcos[i]["segmento"], i))
    return rutas


def mejorar(arcos, tareas, opciones, col, cap, dist, ant, rutas, limite):
    """Aplica la búsqueda local a las rutas dadas y devuelve la ruta final con sus revisiones."""
    DE = [a["de"] for a in arcos]
    A = [a["a"] for a in arcos]
    L = [a["largo_m"] for a in arcos]

    def D(r, x, y):
        return dist[1 if r == 0 else 2][x][y]

    def costo_ruta(r, ruta):
        c, pos = 0.0, ETQ
        for _, i in ruta:
            c += D(r, pos, DE[i]) + L[i]
            pos = A[i]
        return c + D(r, pos, ETQ)

    dem = {s: t[col] for s, t in tareas.items()}
    rutas = [list(ruta) for ruta in rutas]
    carga = [sum(dem[s] for s, _ in ruta) for ruta in rutas]
    total = sum(costo_ruta(r, ruta) for r, ruta in enumerate(rutas))
    inicial = total

    def vecinos(r, ruta, k1, k2):
        prev = A[ruta[k1 - 1][1]] if k1 > 0 else ETQ
        sig = DE[ruta[k2 + 1][1]] if k2 + 1 < len(ruta) else ETQ
        return prev, sig

    def mejor_puesto(r, prev, sig, s):
        return min((D(r, prev, DE[j]) + L[j] + D(r, A[j], sig), j) for j in opciones[s])

    cuenta = {"single insertion": 0, "double insertion": 0, "swap": 0}
    iteraciones, t1, convergio = 0, time.perf_counter(), False
    while True:
        if time.perf_counter() - t1 > limite:
            break
        mejor = (-EPS, None)
        # single insertion y double insertion
        for tam in (1, 2):
            for r, ruta in enumerate(rutas):
                if len(ruta) <= tam:
                    continue
                for k in range(len(ruta) - tam + 1):
                    bloque = ruta[k:k + tam]
                    prev, sig = vecinos(r, ruta, k, k + tam - 1)
                    i0, i1 = bloque[0][1], bloque[-1][1]
                    interno = sum(L[i] for _, i in bloque)
                    if tam == 2:
                        interno += D(r, A[i0], DE[i1])
                    quitar = D(r, prev, DE[i0]) + interno + D(r, A[i1], sig) - D(r, prev, sig)
                    d_bloque = sum(dem[s] for s, _ in bloque)
                    for r2, ruta2 in enumerate(rutas):
                        if r2 != r and carga[r2] + d_bloque > cap + 1e-7:
                            continue
                        sec = ruta2 if r2 != r else ruta[:k] + ruta[k + tam:]
                        pn = ETQ
                        for g in range(len(sec) + 1):
                            nn = DE[sec[g][1]] if g < len(sec) else ETQ
                            base = D(r2, pn, nn)
                            if tam == 1:
                                for j in opciones[bloque[0][0]]:
                                    delta = D(r2, pn, DE[j]) + L[j] + D(r2, A[j], nn) - base - quitar
                                    if delta < mejor[0]:
                                        mejor = (delta, ("single insertion", r, k, r2, g, (j,)))
                            else:
                                delta = D(r2, pn, DE[i0]) + interno + D(r2, A[i1], nn) - base - quitar
                                if delta < mejor[0]:
                                    mejor = (delta, ("double insertion", r, k, r2, g, (i0, i1)))
                            if g < len(sec):
                                pn = A[sec[g][1]]
        # swap
        pos = [(r, k) for r, ruta in enumerate(rutas) for k in range(len(ruta))]
        for x in range(len(pos)):
            r, k = pos[x]
            sa, ia = rutas[r][k]
            pa, na = vecinos(r, rutas[r], k, k)
            viejo_a = D(r, pa, DE[ia]) + L[ia] + D(r, A[ia], na)
            for y in range(x + 1, len(pos)):
                r2, k2 = pos[y]
                sb, ib = rutas[r2][k2]
                if r != r2 and (carga[r] - dem[sa] + dem[sb] > cap + 1e-7
                                or carga[r2] - dem[sb] + dem[sa] > cap + 1e-7):
                    continue
                if r == r2 and k2 == k + 1:
                    prev, sig = vecinos(r, rutas[r], k, k2)
                    viejo = D(r, prev, DE[ia]) + L[ia] + D(r, A[ia], DE[ib]) + L[ib] + D(r, A[ib], sig)
                    nuevo, jb_, ja_ = min(
                        (D(r, prev, DE[jb]) + L[jb] + D(r, A[jb], DE[ja]) + L[ja] + D(r, A[ja], sig), jb, ja)
                        for jb in opciones[sb] for ja in opciones[sa])
                    delta = nuevo - viejo
                else:
                    pb, nb = vecinos(r2, rutas[r2], k2, k2)
                    viejo_b = D(r2, pb, DE[ib]) + L[ib] + D(r2, A[ib], nb)
                    cb, jb_ = mejor_puesto(r, pa, na, sb)
                    ca, ja_ = mejor_puesto(r2, pb, nb, sa)
                    delta = cb + ca - viejo_a - viejo_b
                if delta < mejor[0]:
                    mejor = (delta, ("swap", r, k, r2, k2, (jb_, ja_)))
        if mejor[1] is None:
            convergio = True
            break
        delta, (tipo, r, k, r2, g, js) = mejor
        if tipo == "swap":
            sa, sb = rutas[r][k][0], rutas[r2][g][0]
            rutas[r][k], rutas[r2][g] = (sb, js[0]), (sa, js[1])
            carga[r] += dem[sb] - dem[sa]
            carga[r2] += dem[sa] - dem[sb]
        else:
            tam = 1 if tipo == "single insertion" else 2
            bloque = rutas[r][k:k + tam]
            del rutas[r][k:k + tam]
            nuevo = [(bloque[0][0], js[0])] if tam == 1 else bloque
            rutas[r2][g:g] = nuevo
            d_bloque = sum(dem[s] for s, _ in bloque)
            carga[r] -= d_bloque
            carga[r2] += d_bloque
        nuevo_total = sum(costo_ruta(q, ruta) for q, ruta in enumerate(rutas))
        if abs(nuevo_total - (total + delta)) > 1e-4:
            raise RuntimeError(f"{tipo} cambió el total en {nuevo_total - total}, se calculó {delta}")
        total = nuevo_total
        cuenta[tipo] += 1
        iteraciones += 1
    segundos = time.perf_counter() - t1

    # ruta completa y revisiones de heuristica.py
    movimientos = []
    for r, ruta in enumerate(rutas):
        v, viaje, posn, c = (1 if r == 0 else 2), r + 1, ETQ, 0.0

        def mover(i, modo, dagr):
            a = arcos[i]
            movimientos.append({"viaje": viaje, "arco_id": a["id"], "de": a["de"], "a": a["a"],
                                "segmento": a.get("segmento"), "rol": a["rol"], "modo": modo,
                                "costo_m": costo_arco(a, viaje), "demanda_agregada_kg": dagr,
                                "carga_despues_kg": c})
        for s, i in ruta:
            for ia in reconstruir(posn, DE[i], ant[v][posn], arcos):
                mover(ia, "transito", 0.0)
            c += dem[s]
            mover(i, "servicio", dem[s])
            posn = A[i]
        for ia in reconstruir(posn, ETQ, ant[v][posn], arcos):
            mover(ia, "transito", 0.0)
    rev = revisar({"movimientos": movimientos}, arcos, tareas, opciones, col, cap)
    total_mov = sum(m["costo_m"] for m in movimientos)
    rev["total_igual_a_busqueda"] = abs(total_mov - total) <= 1e-3
    return {"inicial_m": inicial, "final_m": total_mov, "iteraciones": iteraciones,
            "movimientos_aplicados": cuenta, "segundos": segundos, "convergio": convergio,
            "revisiones": rev, "movimientos": movimientos, "rutas": rutas,
            "carga_kg": [sum(dem[s] for s, _ in ruta) for ruta in rutas]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("instancia")
    p.add_argument("heuristica")
    p.add_argument("salida")
    p.add_argument("--referencias", nargs="+", required=True)
    p.add_argument("--limite", type=float, default=300.0)
    p.add_argument("--todas", action="store_true")
    arg = p.parse_args()

    inst, arcos, adyacencia, tareas, opciones, nodos = cargar(arg.instancia)
    optimo = {}
    for r in arg.referencias:
        d = json.load(open(r, encoding="utf-8"))
        if d["highs"]["estado"] == "Optimal":
            optimo[d["corrida"]] = d["highs"]["objetivo_m"]

    t0 = time.perf_counter()
    dist, ant = {1: {}, 2: {}}, {1: {}, 2: {}}
    for v in (1, 2):
        for o in sorted(nodos):
            dist[v][o], ant[v][o] = dijkstra(o, arcos, adyacencia, nodos, v)
    print(f"Dijkstra: {time.perf_counter() - t0:.2f} s", flush=True)

    filas_h = json.load(open(arg.heuristica, encoding="utf-8"))["filas"]
    if not arg.todas:
        mejores = {}
        for f in filas_h:
            if f.get("factible") and (f["corrida"] not in mejores
                                      or f["total_m"] < mejores[f["corrida"]]["total_m"]):
                mejores[f["corrida"]] = f
        filas_h = [mejores[n] for n in sorted(mejores)]

    salida = []
    for fh in filas_h:
        n, col, cap = fh["corrida"], fh["horizonte"], fh["capacidad_kg"]
        rutas = rutas_de(fh["movimientos"], arcos, fh["viajes"])
        res = mejorar(arcos, tareas, opciones, col, cap, dist, ant, rutas, arg.limite)
        inicial, total_mov = res["inicial_m"], res["final_m"]
        if abs(inicial - fh["total_m"]) > 1e-3:
            raise SystemExit(f"corrida {n}: el costo inicial {inicial} no coincide con {fh['total_m']}")
        rev, cuenta, iteraciones = res["revisiones"], res["movimientos_aplicados"], res["iteraciones"]
        en_sector = [m for m in res["movimientos"] if m["rol"] not in ("etq_ida", "etq_vuelta")]
        fila = {"corrida": n, "horizonte": col, "capacidad_kg": cap, "regla_inicial": fh["regla"],
                "inicial_m": round(inicial, 3), "final_m": round(total_mov, 3),
                "mejora_m": round(inicial - total_mov, 3), "iteraciones": iteraciones,
                "movimientos_aplicados": cuenta, "segundos": round(res["segundos"], 2),
                "convergio": res["convergio"], "viajes": len(res["rutas"]), "revisiones": rev,
                "factible": all(rev.values()),
                "sector_m": round(sum(m["costo_m"] for m in en_sector), 3),
                "sin_recoger_sector_m": round(sum(m["costo_m"] for m in en_sector if m["modo"] == "transito"), 3),
                "etq_m": round(total_mov - sum(m["costo_m"] for m in en_sector), 3),
                "rutas": [[[s, arcos[i]["id"]] for s, i in ruta] for ruta in res["rutas"]]}
        if n in optimo:
            fila["optimo_highs_m"] = round(optimo[n], 3)
            fila["inicial_sobre_optimo_pct"] = round(100 * (inicial - optimo[n]) / optimo[n], 2)
            fila["final_sobre_optimo_pct"] = round(100 * (total_mov - optimo[n]) / optimo[n], 2)
        salida.append(fila)
        fallas = [k for k, ok in rev.items() if not ok]
        print(f"corrida {n} ({col}, {cap:.0f} kg) | inicio '{fh['regla']}' {inicial:.1f} m "
              f"(+{fila.get('inicial_sobre_optimo_pct')} %) | final {total_mov:.1f} m "
              f"(+{fila.get('final_sobre_optimo_pct')} %) | sector {fila['sector_m']:.1f} | "
              f"iteraciones {iteraciones} {cuenta} | {res['segundos']:.1f} s | "
              f"convergió {res['convergio']} | revisiones: {'todas bien' if not fallas else fallas}",
              flush=True)

    json.dump({"filas": salida, "limite_s": arg.limite}, open(arg.salida, "w", encoding="utf-8"),
              ensure_ascii=False)
    print("guardado:", arg.salida)


if __name__ == "__main__":
    main()
